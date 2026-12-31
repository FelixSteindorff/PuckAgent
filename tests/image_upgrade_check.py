#!/usr/bin/env python3
"""Plays server/UPGRADE.md through on a throwaway installation, there and back.

    git archive <commit from before the separation> | tar x -C old
    docker build --build-arg WITH_BROWSER=1 -t puck-old old
    docker build --build-arg WITH_BROWSER=1 -t puck-new .
    docker build -t puck-tresor tresor
    cd tresor && python ../tests/image_upgrade_check.py puck-old puck-new puck-tresor

The commands and files are taken out of the guide itself, from the blocks marked ``run:`` and
``file:``, so the guide cannot say something else than what was tried. The installation is the
repository's own docker-compose.yml with the old image, a workspace folder, a browser with a
cookie, files, a key in the vault and a connector's program. Then: step 1, back, step 1 again,
the backup; and as a second part: step 1, step 2 with a Vaultwarden, back from step 2, back from
step 1. A last argument ``1`` or ``2`` plays one part only, so that two can run at once (each
has a network of its own).

Needs Docker, and Python with ``cryptography`` and the packages of tresor/. Removes the
containers, networks, volumes, image names and the folder it made."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tresor"), str(ROOT / "tresor/tests"), str(ROOT / "tresor/tests/live")]
GUIDE = (ROOT / "server/UPGRADE.md").read_text("utf-8")
ID = f"puck-upgrade-{os.getpid()}"
TOKEN = "t" * 40
NOTE = "a note from before"
CONNECTOR = """
import { createInterface } from "node:readline";
const say = (id, result) => console.log(JSON.stringify({ jsonrpc: "2.0", id, result }));
createInterface({ input: process.stdin }).on("line", (line) => {
  const { id, method, params } = JSON.parse(line);
  if (method === "initialize") say(id, { protocolVersion: params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "t", version: "1" } });
  if (method === "tools/list") say(id, { tools: [{ name: "who", inputSchema: { type: "object", properties: {} } }] });
  if (method === "tools/call") say(id, { content: [{ type: "text", text: "connector as " + process.getuid() + " " + process.env.MY_KEY }] });
});
"""
CONFIG = """
data_dir = "/data"
[llm]
provider = "openai"
model = "test"
stream = false
max_retries = 0
[agent]
workspace = "/workspace"
[sentinel]
mode = "auto"
always_ask_tools = []
[server]
auth = true
[[mcp.servers]]
name = "test"
command = "node"
args = ["/data/connectors/test/main.mjs"]
risk = "safe"
env = { MY_KEY = "{{vault:TEST_KEY}}" }
"""
HELPER = """
services:
  helper:
    image: {image}
    user: "0:0"
    entrypoint: ["python", "/check/helper.py", "serve"]
    init: true
    volumes: ["{image_dir}:/check:ro,z"]
    networks: {{default: {{aliases: [www.shop.com]}}}}
networks:
  # looks public, as Puck's browser opens no other addresses, and leads nowhere
  default:
    internal: true
    ipam: {{config: [{{subnet: 11.77.{net}.0/24}}]}}
"""
VAULTWARDEN = """
services:
  vaultwarden:
    image: vaultwarden/server:1.38.0
    environment:
      ROCKET_PORT: "443"
      ROCKET_TLS: '{certs="/tls/cert.pem",key="/tls/key.pem"}'
    tmpfs: [/data]
    volumes: ["./tls:/tls:ro,z"]
    ports: ["127.0.0.1::443"]
    networks: [tresor-outside]
"""
bad: list[str] = []


def check(what: str, ok: object, seen: object = "") -> None:
    print(("ok   " if ok else "BAD  ") + what + ("" if ok else f": {str(seen)[-600:]}"), flush=True)
    if not ok:
        bad.append(what)


def blocks(kind: str) -> dict[str, str]:
    found = re.findall(rf"<!-- {kind}: (\S+) -->\n```\w+\n(.*?)```", GUIDE, re.S)
    return {name: text.replace("puck-app:", f"{ID}:") for name, text in found}


RUN, FILE = blocks("run"), blocks("file")
# as the guide says for somebody who has an override file
RUN["step1"] = RUN["step1"].replace(".yml:puck", ".yml:docker-compose.override.yml:puck")


class Place:
    """The folder of the installation."""

    def __init__(self, folder: Path, old: str, new: str, tresor: str):
        self.folder, self.old, self.new, self.tresor = folder, old, new, tresor
        self.count, self.owned = 0, False
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
        self.env |= {"COMPOSE_PROJECT_NAME": ID, "APP": "app", "SHELL_IMAGE": old}
        self.env["SERVICES"] = "app helper daemon"

    def sh(self, text: str, check: bool = True, stdin: str = "") -> str:
        """As somebody at the server types it. Nobody can type a password here: what the guide
        does with sudo, a container does as root in the same folder."""
        sudo = (
            "sudo() { docker run --rm -i --user 0:0 --security-opt label=disable "
            '-v "$PWD:$PWD" -w "$PWD" --entrypoint env "$SHELL_IMAGE" "$@"; }\n'
        )
        done = subprocess.run(
            ["bash", "-c", "set -eo pipefail\n" + sudo + text],
            cwd=self.folder, env=self.env, input=stdin, capture_output=True, text=True,
            timeout=300,
        )  # fmt: skip
        if check and done.returncode:
            raise RuntimeError(f"{text}\n{done.stdout[-1500:]}\n{done.stderr[-3000:]}")
        return done.stdout

    def guide(self, *names: str) -> str:
        """Blocks of the guide, in one shell, as its variables have to stay."""
        print(f"--   {', '.join(names)}", flush=True)
        return self.sh("\n".join([RUN["names"], *(RUN[name] for name in names)]))

    def api(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        order = f"docker compose exec -T helper python /check/helper.py call {TOKEN}"
        status, answer = json.loads(self.sh(order, stdin=json.dumps([method, path, body])))
        return status, answer

    def up(self) -> None:
        for _ in range(90):
            try:
                if self.api("GET", "/api/health")[0] == 200:
                    return
            except (RuntimeError, ValueError):
                pass
            time.sleep(1)
        raise RuntimeError(self.sh("docker compose logs --tail 60 app 2>&1", False))

    def healthy(self, service: str) -> None:
        """Half a minute, as the guide says: Docker looks that often."""
        for _ in range(45):
            state = self.sh(
                "docker inspect -f '{{.State.Health.Status}}' "
                f"$(docker compose ps -aq {service})", False
            )  # fmt: skip
            if state.strip() == "healthy":
                return
            time.sleep(1)

    def ask(self, tool: str, **args: Any) -> str:
        """A message in the chat, and what the tool gave back."""
        return self.answer(self.say(tool, **args))

    def say(self, tool: str, **args: Any) -> int:
        self.count += 1
        text = f"For www.shop.com: DO {self.count} {tool} {json.dumps(args)} END"
        status, out = self.api("POST", "/api/threads/main/send", {"text": text})
        assert status == 200, out
        return self.count

    def answer(self, number: int) -> str:
        want = re.compile(rf"RESULT {number} (.*?) DONE", re.S)
        events: Any = ""
        for _ in range(120):
            events = self.api("GET", "/api/threads/main/events?limit=20")[1]["events"]
            for event in reversed(events):
                if event.get("type") != "tool" and (found := want.search(str(event.get("text")))):
                    return found[1]
            time.sleep(0.5)
        return f"no answer: {json.dumps(events)[-1500:]}"


def make_old(place: Place) -> None:
    folder = place.folder
    text = (ROOT / "docker-compose.yml").read_text("utf-8")
    text = text.replace("image: nanomuse:latest", f"image: {place.old}").replace(
        "    build: .\n", ""
    )
    text = text.replace("- ./workspace:/workspace", "- ./workspace:/workspace:z")
    text = text.replace("config.toml:ro", "config.toml:ro,z")
    # no port: everything here talks inside the network
    text = re.sub(r"    ports:\n(      .*\n)+", "", text)
    (folder / "docker-compose.yml").write_text(text)
    # the network and the helper are part of "his" installation, as an override file is
    (folder / "docker-compose.override.yml").write_text(
        HELPER.format(image=place.old, image_dir=ROOT / "tests/image", net=100 + os.getpid() % 150)
    )
    # without a line break at the end, as editors leave it
    (folder / ".env").write_text(
        f"NANOMUSE_SERVER_TOKEN={TOKEN}\nNANOMUSE_LLM_API_KEY=none\n"
        "NANOMUSE_LLM_BASE_URL=http://helper:9000/v1"
    )
    (folder / "config").mkdir()
    (folder / "config/config.toml").write_text(CONFIG)
    (folder / "config/config.toml").chmod(0o644)
    place.sh(
        "mkdir workspace; docker compose run --rm --no-deps -T --entrypoint sh app -c '"
        "mkdir -p /data/connectors/test; cat > /data/connectors/test/main.mjs'",
        stdin=CONNECTOR,
    )
    place.sh("docker compose run --rm --no-deps -T app vault set TEST_KEY --value from-the-vault")
    # left by somebody as root, which the new container could not put right by itself
    place.sh("sudo sh -c 'umask 077; echo root > workspace/by-root.txt'")
    place.sh("docker compose up -d app helper daemon")
    place.up()
    place.ask("shell", command=f"mkdir -p old && echo '{NOTE}' > old/note.txt && chmod 600 old/*")


def works(place: Place, who: str) -> None:
    """What somebody would notice: the chat, commands, files, a connector, the sign-ins."""
    place.up()
    said = place.ask("shell", command="id -u; cat old/note.txt; echo x >> old/note.txt")
    check(f"commands run as {who} and have the old files", said.split()[:1] == [who], said)
    check("  the note is there", NOTE in said, said)
    said = place.ask("files", action="read", path="old/note.txt")
    check("  Puck reads what the command changed", NOTE in said and "x" in said, said)
    said = place.ask("test__who")
    # Puck itself takes the key's value out of what the model gets to see
    check("  the connector runs, with its key", f"as {who} [REDACTED:TEST_KEY]" in said, said)
    said = place.ask("shell", command="ls /data 2>&1; cat /data/vault* >/dev/null 2>&1 && echo got")
    shut = "audit" not in said and "got" not in said
    check("  commands and Puck's keys: " + ("shut" if who == "1500" else "open"),
          shut == (who == "1500"), said)  # fmt: skip
    said = place.ask("browser", action="navigate", url="http://www.shop.com/")
    said += place.ask("browser", action="extract")
    check("  the browser is still signed in", "visit=first" in said, said)
    check("  the daemon runs", "running" in place.sh(
        "docker inspect -f '{{.State.Status}} {{.RestartCount}}' $(docker compose ps -aq daemon)"
    ))  # fmt: skip


def step_one(place: Place) -> None:
    out = place.guide("keep", "save")
    check("the backup has files", int(out.split()[-1]) > 20, out)
    strangers = "by-root.txt" in place.guide("owners")
    check("a stranger's file is found, once", strangers != place.owned, strangers)
    place.owned = True
    place.guide("own")
    left = place.guide("owners").split("container: ")[1].split("\n", 1)[1]
    check("nothing belongs to a stranger", not left.strip(), left)
    text = FILE["puck-apart.yml"]
    # "copy the block and change the name"
    both = text + text[text.index("  app:") :].replace("  app:", "  daemon:")
    (place.folder / "puck-apart.yml").write_text(both)
    place.guide("step1")
    works(place, "1500")
    place.healthy("app")
    out = place.guide("check1")
    check("no complaints", "no complaints" in out and "healthy" in out, out)
    check("Puck itself is an ordinary user", re.search(r"^\s*\d+ 1000$", out, re.M), out)


def step_two(place: Place) -> None:
    from bitwarden import Server
    from person import Person
    from tls import write as write_tls

    folder = place.folder
    write_tls(folder / "tls", ["vaultwarden", "localhost"])
    (folder / "tls/key.pem").chmod(0o644)
    guard = folder / "tresor/guard"
    guard.mkdir(parents=True)
    shutil.copy(folder / "tls/ca.pem", guard)
    place.guide("keys")
    listed = place.sh("sudo ls -ln tresor tresor/guard tresor/app")
    check("only their owners read the key files", listed.count("-r--------") == 4, listed)
    (folder / "puck-tresor.yml").write_text(
        FILE["puck-tresor.yml"].replace("image: puck-tresor", f"image: {place.tresor}")
    )
    place.guide("step2")
    (folder / "vaultwarden.yml").write_text(VAULTWARDEN)
    more = "docker compose $(grep ^COMPOSE_FILE= .env | cut -d= -f2 | sed 's/^/-f /; s/:/ -f /g')"
    place.sh(f"{more} -f vaultwarden.yml up -d --no-build vaultwarden")
    works(place, "1500")
    place.healthy("tresor")
    out = place.guide("check2")
    check("the vault is there and shows a code", "healthy" in out and "-" in out, out)
    code = out.strip().splitlines()[-1]

    port = place.sh(f"{more} -f vaultwarden.yml port vaultwarden 443").strip().rsplit(":", 1)[1]
    server = Server(f"https://localhost:{port}", str(folder / "tls/ca.pem"))
    owner, puck = (server.register(f"{name}@example.org") for name in ("owner", "puck"))
    org, key, ids = server.share(owner, puck, ["Puck"])
    server.add_login(
        owner,
        org,
        key,
        ids["Puck"],
        "Shop",
        "customer",
        "shop-pw",
        [("https://shop.com", None)],
        "",
    )
    status, info = place.api("GET", "/api/tresor")
    check("the web app has the entry", status == 200 and info.get("available"), info)
    person = Person(info["key"], lambda message: place.api("POST", "/api/tresor", message)[1])
    person.pair(code)
    account = {"server": "https://vaultwarden", "email": puck.email, "password": puck.password}
    found = person.change("account", **account)
    check("the vault reaches the password manager", found.get("collections"), found)
    person.change("collection", id=found["collections"][0]["id"])
    person.change("pin", pin="482913")
    number = place.say("saved_login", action="request", url="https://www.shop.com/", reason="test")
    for _ in range(60):
        if place.api("GET", "/api/tresor")[1].get("waiting"):
            break
        time.sleep(0.5)
    out = person.answer(kind="pin", pin="482913")
    check("a yes with the PIN opens it", out.get("vault", {}).get("open"), out)
    said = place.answer(number)
    check(
        "Puck hears of it, and not the password", "agreed" in said and "shop-pw" not in said, said
    )
    said = place.ask("shell", command="cat /run/tresor/token || echo shut")
    check("commands cannot read the key to the vault", "shut" in said, said)


def first(place: Place) -> None:
    print("== before", flush=True)
    works(place, "1000")
    print("== step 1", flush=True)
    step_one(place)
    place.ask("shell", command="echo made-later > old/later.txt; chmod 600 old/later.txt")
    print("== back", flush=True)
    place.guide("back1")
    works(place, "1000")
    said = place.ask("shell", command="cat old/later.txt")
    check("what came later is there too", "made-later" in said, said)
    print("== step 1 again, then the backup", flush=True)
    step_one(place)
    place.ask("shell", command="rm old/note.txt")
    place.guide("restore")
    works(place, "1000")


def second(place: Place) -> None:
    print("== step 1 and step 2", flush=True)
    step_one(place)
    step_two(place)
    print("== back from step 2", flush=True)
    place.guide("back2")
    works(place, "1500")
    left = place.sh("docker compose ps -a --format '{{.Service}}'")
    check("the vault is gone", "tresor" not in left, left)
    status, info = place.api("GET", "/api/tresor")
    check("and its entry", not (status == 200 and info.get("available")), info)
    print("== back from step 1", flush=True)
    place.guide("back1")
    works(place, "1000")
    out = place.guide("gone2").split()
    check("the vault's volume is named and its keys are gone",
          out[-1] == f"{ID}_tresor-data" and not (place.folder / "tresor").exists(), out)  # fmt: skip


def rehearse(place: Place, parts: str) -> None:
    make_old(place)
    place.ask("browser", action="navigate", url="http://www.shop.com/")
    # the guide builds it here
    place.sh(f"docker tag {place.new} {ID}:apart")
    if "1" in parts:
        first(place)
    if "2" in parts:
        second(place)


def main() -> None:
    folder = Path(tempfile.mkdtemp(prefix=f"{ID}-"))
    place = Place(folder, *sys.argv[1:4])
    try:
        rehearse(place, sys.argv[4] if len(sys.argv) > 4 else "12")
    finally:
        if os.environ.get("KEEP"):
            print(f"kept: {ID} in {folder}")
        else:
            ids = f"--filter label=com.docker.compose.project={ID}"
            place.sh(
                f"docker ps -aq {ids} | xargs -r docker rm -f\n"
                f"docker network ls -q {ids} | xargs -r docker network rm\n"
                f"docker volume ls -q {ids} | xargs -r docker volume rm\n"
                f"docker rmi {ID}:before {ID}:apart\n"
                "sudo find . -mindepth 1 -delete",
                check=False,
            )
            folder.rmdir()
    print("not right: " + ", ".join(bad) if bad else "all right")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
