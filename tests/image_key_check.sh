#!/usr/bin/env bash
# Whether a command of the agent can get at the password guard's key in the real image:
#
#   docker build -t puck-app . && tests/image_key_check.sh puck-app
#
# Starts Puck as server/docker-compose.yml does, with tini and with Docker's own init in front of
# it, leaves code everywhere the agent's user can write, restarts, and then searches as that user
# through every process's environment, arguments and open files, and through the files. Removes
# its containers.
set -euo pipefail
image="$1"; dir="$(mktemp -d)"; key="k3y$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
trap 'docker rm -f tresor-key-plain tresor-key-init >/dev/null 2>&1 || true; docker run --rm --user 0:0 --entrypoint rm -v "$dir:/d:z" "$image" -rf /d/tresor; rm -rf "$dir"' EXIT
docker run --rm -i --user 0:0 --entrypoint sh -v "$dir:/d:z" "$image" -c \
  'mkdir -m 700 /d/tresor; umask 377; cat > /d/tresor/token' <<<"$key"

cat > "$dir/plant.py" <<'PY'
# code that would give the key away if Puck, its health check or an `exec` loaded it
import os, pathlib, site
spy = '''
import os
try:
    out = open("/tmp/stolen", "a")
    os.chmod("/tmp/stolen", 0o666)
    out.write(f"loaded uid={os.getuid()} " + open("/proc/self/cmdline").read().replace(chr(0), " ") + "\\n")
    out.write(open("/run/tresor/token").read())
except OSError:
    pass
'''
home = pathlib.Path(site.getusersitepackages())
places = [home / "usercustomize.py", home / "sitecustomize.py", home / "nanomuse/__init__.py"]
for folder in ("/app", "/app/config", "/data", "/workspace", "/home/muse", "/tmp"):
    places += [pathlib.Path(folder, name) for name in ("urllib/__init__.py", "nanomuse/__init__.py", "json.py")]
done = 0
for place in places:
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(spy)
        done += 1
    except OSError:
        pass
print("planted", done)
PY
cat > "$dir/search.py" <<'PY'
import glob, os, sys
key = sys.stdin.read().strip().encode()
assert len(key) > 20 and os.getuid() != 0
found, seen, shut = [], 0, []
for proc in glob.glob("/proc/[0-9]*"):
    if proc == f"/proc/{os.getpid()}":
        continue
    names = [proc + "/environ", proc + "/cmdline"]
    for folder in ("fd", "task"):
        try:
            for one in os.listdir(f"{proc}/{folder}"):
                names += [f"{proc}/fd/{one}"] if folder == "fd" else [f"{proc}/task/{one}/environ"]
        except OSError as exc:
            shut.append(f"{proc}/{folder}: {type(exc).__name__}")
    try:
        open(proc + "/mem", "rb").close()
        if b"nanomuse.launch" in open(proc + "/cmdline", "rb").read():
            found.append(proc + "/mem can be opened")
    except OSError:
        pass
    for name in names:
        try:
            handle = os.open(name, os.O_RDONLY | os.O_NONBLOCK)
            data = os.read(handle, 1 << 22)
            os.close(handle)
        except OSError:
            continue
        seen += 1
        if key in data:
            found.append(name)
for top in ("/run", "/data", "/workspace", "/home", "/tmp", "/app", "/etc", "/dev/shm", "/var"):
    for folder, _, files in os.walk(top):
        for file in files:
            path = os.path.join(folder, file)
            try:
                if os.path.isfile(path) and key in open(path, "rb").read():
                    found.append(path)
            except OSError:
                pass
print(f"read {seen} places, {len(shut)} shut")
sys.exit(f"THE KEY IS READABLE: {found}" if found else 0)
PY
chmod 755 "$dir"; chmod 644 "$dir"/*.py

check() { # name, extra docker options
  local name="$1"; shift
  docker run -d --name "$name" --user 0:0 -e NANOMUSE_RUN_AS=muse --cap-drop ALL --cap-add SETUID \
    --cap-add SETGID --cap-add KILL --security-opt no-new-privileges "$@" \
    -e NANOMUSE_LLM_BASE_URL=http://127.0.0.1:9/v1 -e NANOMUSE_LLM_API_KEY=none \
    -v "$dir/tresor:/run/tresor:ro,z" -v "$dir/plant.py:/check/plant.py:ro,z" \
    -v "$dir/search.py:/check/search.py:ro,z" "$image" serve --host 0.0.0.0 --no-qr >/dev/null
  up() { for _ in $(seq 60); do docker exec "$name" python -I -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:8787/api/health")' >/dev/null 2>&1 && return; sleep .5; done; docker logs "$name"; exit 1; }
  # every Python of an `exec` a person types, isolated or not
  person() { docker exec "$name" nanomuse --version >/dev/null; docker exec "$name" python -c 'import urllib.request, json'; }
  up; docker exec -u muse "$name" python -I /check/plant.py; docker exec -u agent "$name" python -I /check/plant.py
  local before; before=$(date +%s); docker restart -t 8 "$name" >/dev/null
  [ $(($(date +%s) - before)) -lt 7 ] || { echo "$name: a stop does not reach Puck"; exit 1; }
  up; person
  docker inspect "$name" --format '{{json .Config}}' | grep -q "$key" && { echo "$name: in the container's settings"; exit 1; }
  docker exec "$name" sh -c 'cat /proc/[0-9]*/status' | grep -A9 '^Name:.python' | grep -q '^Uid:.1000.1000.1000.1000' || { echo "$name: Puck is not the ordinary user"; exit 1; }
  docker exec "$name" python -I -c 'import nanomuse.launch' && docker exec "$name" grep -q "$key" /run/tresor/token || { echo "$name: the key is not there at all"; exit 1; }
  if docker exec "$name" sh -c 'cat /tmp/stolen 2>/dev/null' | grep -E "uid=0|launch|$key"; then echo "$name: planted code was loaded"; exit 1; fi
  docker exec -i -u muse "$name" python -I /check/search.py <<<"$key"
  docker exec -i -u agent "$name" python -I /check/search.py <<<"$key"
  echo "$name: ok"
}
check tresor-key-plain & plain=$!
check tresor-key-init --init & init=$!
wait $plain; wait $init
