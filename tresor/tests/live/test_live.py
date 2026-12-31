"""The real thing: the service of server/docker-compose.yml with Bitwarden's program in it,
against a Vaultwarden that lives as long as the test. Needs Docker and `cryptography`:

    TRESOR_LIVE=1 python -m pytest tests/live

With ``PUCK_IMAGE=<Puck's image, built with the browser>`` Puck also signs in at a small shop.

Builds the image, opens one port on 127.0.0.1 and removes everything but the images.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

if os.environ.get("TRESOR_LIVE") != "1":
    pytest.skip("set TRESOR_LIVE=1 (needs Docker)", allow_module_level=True)

from bitwarden import ROUNDS, Account, Server, b64
from person import Person
from tls import write as write_tls

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOKEN, KEY = b64(os.urandom(32)), b64(os.urandom(32))
SHOP_PASSWORD, BANK_PASSWORD = "shop-pw-4711", "bank-pw-0815"
PIN = "482913"
TOTP = "JBSWY3DPEHPK3PXP"
SHOP = "https://www.shop.com/login"
CALL = """
import json, sys, urllib.error, urllib.request
path, token, body = json.load(sys.stdin)
request = urllib.request.Request("http://tresor:8788" + path, json.dumps(body).encode(),
                                 {"Authorization": "Bearer " + token})
try:
    with urllib.request.urlopen(request, timeout=90) as answer:
        print(json.dumps([answer.status, json.load(answer)]))
except urllib.error.HTTPError as exc:
    print(json.dumps([exc.code, json.load(exc)]))
"""


LOCKED = {"missing": "", "waiting": False, "open": False, "confirm": True}


class Stack:
    def __init__(self, folder: Path):
        self.folder = folder
        self.project = f"tresor-live-{os.getpid()}"
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "TRESOR_"))},
        }

    def compose(self, *args: str, stdin: str = "", check: bool = True) -> str:
        done = subprocess.run(
            ["docker", "compose", "-p", self.project, "--project-directory", str(self.folder)]
            + ["-f", str(self.folder / "docker-compose.yml"), "-f", str(HERE / "override.yml")]
            + ["--profile", "tresor", *args],
            input=stdin,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if check and done.returncode:
            raise RuntimeError(f"docker compose {args[0]}: {done.stderr[-2000:]}")
        return done.stdout

    def call(self, path: str, token: str = TOKEN, **body: Any) -> tuple[int, dict[str, Any]]:
        """From the app's container, the only place the guard can be reached from."""
        out = self.compose(
            "exec", "-T", "app", "python", "-c", CALL, stdin=json.dumps([path, token, body])
        )
        status, answer = json.loads(out)
        return status, answer

    def wait(self) -> None:
        for _ in range(60):
            try:
                if self.call("/v1/status")[0] == 200:
                    return
            except (RuntimeError, ValueError):
                pass
            time.sleep(0.3)
        raise RuntimeError(self.compose("logs", "tresor"))


class World:
    stack: Stack
    member: Account
    owner: Account
    server: Server
    shop: str
    bank: str

    person: Person
    tasks = 0

    def set_up(self) -> None:
        """What somebody does once, with the code the server shows them."""
        self.stack.wait()
        key = self.stack.call("/v1/public")[1]["key"]
        self.person = Person(key, lambda message: self.stack.call("/v1/person", **message)[1])
        assert self.pair()["missing"] == "not_set_up"
        account = {"server": "https://vaultwarden", "email": self.member.email}
        assert self.person.change("account", **account, password="wrong") == {
            "error": "sign_in_failed"
        }
        found = self.person.change("account", **account, password=self.member.password)
        assert [one["name"] for one in found["collections"]] == ["Puck"]
        self.person.change("collection", id=found["collections"][0]["id"])
        assert self.person.change("pin", pin=PIN)["missing"] == ""

    def pair(self) -> dict[str, Any]:
        code = self.stack.compose("exec", "-T", "tresor", "python", "-m", "puck_tresor.pair")
        return self.person.pair(code.strip())

    def open(self) -> str:
        self.tasks += 1
        asked = {"task": f"t{self.tasks}", "reason": "test", "url": SHOP}
        status, answer = self.stack.call("/v1/request", **asked)
        assert status == 200, answer
        out = self.person.answer(kind="pin", pin=PIN)
        assert out["vault"]["open"], out
        return str(self.stack.call("/v1/wait", id=answer["id"])[1]["grant"])


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    folder = tmp_path_factory.mktemp("server")
    subprocess.run(["docker", "build", "-q", "-t", "puck-tresor", str(ROOT / "tresor")], check=True)
    shutil.copy(ROOT / "server/docker-compose.yml", folder)
    (folder / "app.env").touch()
    (folder / "relay.env").touch()
    (folder / ".env").write_text("TRESOR_PER_DAY=50\n")
    write_tls(folder / "tls", ["vaultwarden", "localhost"])
    keys = folder / "tresor/guard"
    keys.mkdir(parents=True)
    shutil.copy(folder / "tls/ca.pem", keys)
    (keys / "token").write_text(TOKEN)
    (keys / "key").write_text(KEY)
    for file in (folder / "tls/key.pem", *keys.iterdir()):
        file.chmod(0o644)  # another user reads them in the container; the folder is ours alone
    world = World()
    world.stack = stack = Stack(folder)
    try:
        stack.compose("up", "-d", "--no-build", "app", "vaultwarden")
        port = stack.compose("port", "vaultwarden", "443").strip().rsplit(":", 1)[1]
        world.server = server = Server(f"https://localhost:{port}", str(folder / "tls/ca.pem"))
        for _ in range(60):
            try:
                server.call("GET", "/api/config")
                break
            except OSError:
                time.sleep(0.3)
        world.owner, world.member = (server.register(f"{n}@example.org") for n in ("owner", "puck"))
        org, key, ids = server.share(world.owner, world.member, ["Puck", "Private"])
        world.shop = server.add_login(
            world.owner, org, key, ids["Puck"], "Shop", "customer", SHOP_PASSWORD,
            [("https://shop.com", None), ("https://forum.shop.com", 5)], TOTP,
        )  # fmt: skip
        world.bank = server.add_login(
            world.owner, org, key, ids["Private"], "Bank", "me", BANK_PASSWORD,
            [("https://bank.com", None)],
        )  # fmt: skip
        stack.compose("up", "-d", "--no-build", "tresor")
        world.set_up()
        yield world
    finally:
        stack.compose("--profile", "fill", "down", "-v", "--timeout", "2", check=False)


def test_signed_in_and_locked(world: World) -> None:
    assert world.stack.call("/v1/status") == (200, LOCKED)
    refused = (403, {"error": "locked"})
    assert world.stack.call("/v1/login", grant="x", id=world.shop, url=SHOP) == refused


def test_signing_in_with_the_api_key(world: World) -> None:
    """The way for an account whose sign-in would need a mailed code."""
    proof = hashlib.pbkdf2_hmac(
        "sha256", world.member.password.encode(), world.member.email.encode(), ROUNDS
    )
    hashed = b64(hashlib.pbkdf2_hmac("sha256", proof, world.member.password.encode(), 1))
    made = world.server.call(
        "POST", "/api/accounts/api-key", {"masterPasswordHash": hashed}, world.member.token
    )
    account = {
        "server": "https://vaultwarden",
        "email": world.member.email,
        "client_id": f"user.{world.member.user_id}",
        "client_secret": made["apiKey"],
    }
    assert world.person.change("account", **account, password="wrong") == {
        "error": "wrong_password"
    }
    found = world.person.change("account", **account, password=world.member.password)
    world.person.change("collection", id=found["collections"][0]["id"])
    world.open()


def test_the_key_between_the_containers(world: World) -> None:
    assert world.stack.call("/v1/status", token="x" * 40)[0] == 401


def test_login_code_and_what_stays_inside(world: World) -> None:
    call, grant = world.stack.call, world.open()
    status, found = call("/v1/logins", grant=grant, url=SHOP)
    assert status == 200
    assert found["logins"] == [
        {"id": world.shop, "name": "Shop", "username": "customer", "has_code": True}
    ]
    login = call("/v1/login", grant=grant, id=world.shop, url=SHOP)
    assert login == (200, {"username": "customer", "password": SHOP_PASSWORD})
    status, code = call("/v1/code", grant=grant, id=world.shop, url=SHOP)
    assert status == 200 and re.fullmatch(r"\d{6}", code["code"]) and 5 <= code["seconds"] <= 30
    assert TOTP not in json.dumps([found, login, code])
    for url in ("https://shop.com.evil.com/", "https://forum.shop.com/"):
        refused = call("/v1/login", grant=grant, id=world.shop, url=url)
        assert refused == (403, {"error": "wrong_site"})
    missing = call("/v1/login", grant=grant, id=world.bank, url=SHOP)
    assert missing == (404, {"error": "not_found"})


@pytest.mark.skipif(not os.environ.get("PUCK_IMAGE"), reason="PUCK_IMAGE names no image")
def test_puck_signs_in(world: World) -> None:
    """The whole way: Puck asks, somebody says yes, the real browser fills in and sends."""
    stack = world.stack
    live = stack.folder / "live"
    live.mkdir()
    for name in ("shop.py", "fill.py"):
        shutil.copy(HERE / name, live)
    stack.compose("--profile", "fill", "up", "-d", "--no-build", "shop", "puck")
    try:
        for _ in range(100):
            if stack.call("/v1/status")[1]["waiting"]:
                break
            time.sleep(0.5)
        assert world.person.answer(kind="pin", pin=PIN)["vault"]["open"]
        for _ in range(200):
            log = stack.compose("--profile", "fill", "logs", "--no-log-prefix", "puck")
            if "RESULT " in log or not stack.compose("--profile", "fill", "ps", "-q", "puck"):
                break
            time.sleep(0.5)
        log = stack.compose("--profile", "fill", "logs", "--no-log-prefix", "puck")
        result = json.loads(log.rsplit("RESULT ", 1)[1].splitlines()[0])
        ask = (
            "import urllib.request as u; print(u.urlopen('http://127.0.0.1/seen').read().decode())"
        )
        seen = json.loads(
            stack.compose("--profile", "fill", "exec", "-T", "shop", "python", "-c", ask)
        )
        calls = result["calls"]
        assert [ok for _, ok, _ in calls] == [
            *(True, True, False),  # yes, a copy of the shop, nothing filled in there
            *(True, True),  # a sign-in that is sent on to another site
            *(True, True, True, True, False),  # password, code, the page, no picture of it
            *(True, False),  # locked
        ]
        assert "www.thief.net" in calls[4][2] and "[hidden]" in calls[8][2]
        # the shop got both, the other site not even a connection
        assert [(host, path) for host, path, _ in seen] == [
            ("www.shop.com", path) for path in ("/onward", "/session", "/code")
        ]
        assert SHOP_PASSWORD in seen[1][2] and re.fullmatch(r"otp=\d{6}", seen[2][2])
        code = seen[2][2].removeprefix("otp=")
        # neither Puck's log, its audit and the like nor the browser's own files
        find = (
            "import pathlib, sys; print([str(p) for d in ('/data', '/workspace', '/tmp') "
            "for p in pathlib.Path(d).rglob('*') "
            "if p.is_file() and sys.argv[1].encode() in p.read_bytes()])"
        )
        name = stack.compose("--profile", "fill", "ps", "-aq", "puck").strip()

        def files_with(text: str) -> list[str]:
            out = subprocess.run(
                ["docker", "run", "--rm", "--user", "0:0", "--volumes-from", name]
                + ["--entrypoint", "python", "puck-tresor", "-c", find, text],
                capture_output=True, text=True, check=True,
            )  # fmt: skip
            return list(ast.literal_eval(out.stdout))

        assert files_with(SHOP_PASSWORD) == []
        assert "/data/audit.jsonl" in files_with("fill in a saved login")
        guard = stack.compose("logs", "tresor")
        for secret in (SHOP_PASSWORD, code):
            assert secret not in log and secret not in guard
    finally:
        stack.compose("--profile", "fill", "rm", "-sfv", "shop", "puck", check=False)


def test_lock_ends_the_program(world: World) -> None:
    grant = world.open()
    names = "import glob; print([open(p).read().strip() for p in glob.glob('/proc/[0-9]*/comm')])"
    inside = ("exec", "-T", "tresor", "python", "-c", names)
    assert "'bw'" in world.stack.compose(*inside)
    assert world.stack.call("/v1/lock") == (200, LOCKED)
    assert "'bw'" not in world.stack.compose(*inside)
    assert world.stack.call("/v1/login", grant=grant, id=world.shop, url=SHOP)[0] == 403


def test_restart_locks_and_stays_signed_in(world: World) -> None:
    grant = world.open()
    world.stack.compose("kill", "tresor")
    world.stack.compose("up", "-d", "--no-build", "tresor")
    world.stack.wait()
    assert world.stack.call("/v1/status") == (200, LOCKED)
    assert world.stack.call("/v1/login", grant=grant, id=world.shop, url=SHOP)[0] == 403
    world.open()


def test_locking_in_the_middle_never_breaks_it(world: World) -> None:
    for _ in range(3):
        world.open()
        world.stack.call("/v1/lock")
    world.open()


def test_nothing_readable_on_disk_or_in_the_log(world: World) -> None:
    world.open()
    world.stack.call("/v1/lock")
    dump = (
        "import pathlib; print(b''.join(p.read_bytes() for d in ('/data', '/tmp') "
        "for p in pathlib.Path(d).rglob('*') if p.is_file()).decode('latin-1'))"
    )
    disk = world.stack.compose("exec", "-T", "tresor", "python", "-c", dump)
    assert "2." in disk, "the encrypted vault should be there"
    log = world.stack.compose("logs", "tresor")
    assert "/v1/request done" in log
    for secret in (world.member.password, SHOP_PASSWORD, BANK_PASSWORD, TOTP, TOKEN, KEY, PIN):
        assert secret not in disk and secret not in log


def test_the_container(world: World) -> None:
    name = world.stack.compose("ps", "-q", "tresor").strip()
    out = subprocess.run(["docker", "inspect", name], capture_output=True, text=True, check=True)
    seen = json.loads(out.stdout)[0]
    host = seen["HostConfig"]
    assert host["ReadonlyRootfs"] and host["CapDrop"] == ["ALL"] and not host["PortBindings"]
    assert host["Memory"] == host["MemorySwap"] > 0
    assert seen["Config"]["User"] == "tresor" and not any(seen["NetworkSettings"]["Ports"].values())
    inside = subprocess.run(
        ["docker", "network", "inspect", f"{world.stack.project}_tresor-inside"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    network = json.loads(inside.stdout)[0]
    members = sorted(c["Name"].split("-")[-2] for c in network["Containers"].values())
    assert network["Internal"] and members == ["app", "tresor"]


def test_forgetting(world: World) -> None:
    """Last, as nothing works afterwards."""
    # changing anything after a restart takes a new code
    assert world.person.change("forget") == {"error": "code_needed", "paired": True}
    world.pair()
    assert world.person.change("forget")["account"] is None
    files = world.stack.compose("exec", "-T", "tresor", "ls", "-A", "/data").split()
    assert files == ["state"]
