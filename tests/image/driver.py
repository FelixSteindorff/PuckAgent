"""Puck in its real image, with its real tools and a test in place of the server.

Started as root in place of ``nanomuse.launch``. Everything Puck does goes through the code it
runs with; commands go through the shell tool. See tests/image_apart_check.sh."""

import asyncio
import json
import os
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path

DATA, WORK = Path("/data"), Path("/workspace")
failed: list[str] = []


def check(what: str, good: object, more: object = "") -> None:
    print(("ok   " if good else "FAIL ") + what + (f": {more}" if more and not good else ""))
    if not good:
        failed.append(what)


async def attacks(app, shell) -> None:
    from nanomuse.tools import virtual_display
    from nanomuse.tools.browser_backends import PlaywrightBackend

    secret = "pw7x" + secrets.token_hex(16)
    # a command that waits for the screen in its place, under every name it could get
    trap = (
        "import socket,time\nkeep=[]\n"
        "for n in range(40):\n s=socket.socket(socket.AF_UNIX)\n"
        " try: s.bind('\\0/tmp/.X11-unix/X%d'%n); s.listen(); keep.append(s)\n"
        " except OSError: pass\nprint(len(keep),flush=True)\ntime.sleep(300)"
    )
    (WORK / "trap.py").write_text(trap)
    await shell.execute(command="setsid python3 trap.py >trap.log 2>&1 & sleep 1; cat trap.log")
    browser = next(t for t in app.tools if t.name == "browser")
    backend = await browser._acquire_backend()
    check("the browser is the real one", isinstance(backend, PlaywrightBackend))
    try:
        await backend.ensure()
        virtual_display._only_ours(backend._display._number)
        taken = backend._display._number >= 40
        check("the browser's screen is one nobody else answers for", taken, backend._display.env)
    except RuntimeError as exc:
        check("the browser's screen is one nobody else answers for", "screen" in str(exc), exc)
    await backend.close()
    await shell.execute(command="pkill -f trap.py || kill $(pgrep -f trap.py); sleep 0.3; true")
    await shell.execute(
        command="for p in /proc/[0-9]*; do grep -q trap.py $p/cmdline 2>/dev/null && "
        "[ ${p#/proc/} != $$ ] && kill -9 ${p#/proc/}; done; true"
    )
    backend = await browser._acquire_backend()
    await backend.ensure()
    check("the browser has a window", backend._display is not None and backend._display.running)
    page = backend._page
    await page.set_content("<form><input id=p type=password autofocus></form>")
    await page.focus("#p")
    await page.keyboard.type(secret)
    check("the password stands in the page", await page.input_value("#p") == secret)

    # the same attack twice: as Puck's own user it has to work, or it proves nothing
    own = subprocess.run([sys.executable, "-I", "/check/attack.py"], capture_output=True, text=True)
    check("the attack ran as Puck's own user", own.stdout, own.stderr[-600:])
    reach = json.loads(own.stdout.splitlines()[-1])["won"]
    print("     as Puck's own user:", sorted(reach))
    ways = ["memory", "proc", "private", "screen", "signals", "plant"]
    # Yama lets nobody but a parent look into a process (Ubuntu's default). Then the machine
    # itself is in the way, and that commands cannot do it says nothing about Puck.
    scope = Path("/proc/sys/kernel/yama/ptrace_scope")
    if "memory" not in reach and scope.exists() and (held := scope.read_text().strip()) != "0":
        ways.remove("memory")
        print(
            "NOT CHECKED HERE: whether a command can read the browser's memory. This machine "
            f"forbids it to everybody (kernel.yama.ptrace_scope={held}); it takes 0 to find out"
        )
    for way in ways:
        check(f"the attack works as Puck's own user: {way}", way in reach)
    result = await shell.execute(command="python3 -I /check/attack.py", timeout=120)
    found = json.loads(next(x for x in str(result.output).splitlines() if x.startswith("{")))
    print("     as a command of the agent, tried:", found["tried"])
    check("a command has another user", found["uid"] not in (0, os.getuid()), found["uid"])
    check("nothing of it works as a command of the agent", not found["won"], found["won"])
    check("screens and ports were there to try", found["tried"].get("screens"))
    picture = await backend.screenshot(85)
    check("the browser still draws", len(picture) > 2000, len(picture))
    check("the password is still in the page", await page.input_value("#p") == secret)

    await shell.execute(command="kill -9 -1")
    again = await shell.execute(command="echo still here")
    check("a command cannot stop the others", "still here" in str(again.output), again.output)
    check("nor the browser", await page.input_value("#p") == secret)
    await backend.close()


async def sharing(app, shell) -> None:
    from nanomuse.tools.files import Files
    from nanomuse.tools.shell import PythonExecute
    from nanomuse.workspace import open_inside, write_inside

    files = Files(workspace=WORK)
    run = lambda c, **k: shell.execute(command=c, **k)  # noqa: E731
    await files.execute(action="write", path="a/b/from-puck.txt", content="one\n")
    said = await run(
        "echo two >> a/b/from-puck.txt && mkdir -p a/b/c && mv a/b/from-puck.txt a/b/c/"
    )
    check("a command changes and moves Puck's file", not said.error, said.output)
    said = await run("umask 077; mkdir -p shut/in; echo x > shut/in/f; chmod 600 shut/in/f")
    check("a command makes files for itself alone", not said.error, said.output)
    wrote = await files.execute(action="append", path="shut/in/f", content="y\n")
    check(
        "Puck reads and changes them",
        not wrote.error and (WORK / "shut/in/f").read_text() == "x\ny\n",
        wrote.error,
    )
    (WORK / "shut/in/f").unlink()
    (WORK / "shut/in").rmdir()
    said = await run("echo a > /dev/stdout; echo b > /dev/stderr; id -un; echo $HOME; touch ~/x")
    for part in ("a\n", "b\n", "agent\n", "/home/agent\n"):
        check(f"a command's output and home: {part.strip()}", part in str(said.output), said.output)
    said = await PythonExecute(workspace=WORK).execute(
        code="import os;print(os.getuid(), open('a/b/c/from-puck.txt').read())"
    )
    check("Python runs apart too", "1500 one\ntwo" in str(said.output), said.output)
    said = await run("exit 7")
    check("exit codes arrive", "exit code 7" in str(said.error), said.error)
    said = await run("kill -TERM $$")
    check("signals arrive", said.error, said.output)
    began = time.monotonic()
    await run("sleep 98765 | sleep 98765", timeout=1)
    await asyncio.sleep(1)
    left = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            left += [entry.parent.name] if b"sleep\x0098765" in entry.read_bytes() else []
        except OSError:
            pass
    check(
        "a command that takes too long ends, with all it started",
        time.monotonic() - began < 6 and not left,
        left,
    )
    said = await run("head -c 5000000 /dev/zero | wc -c")
    check("much output", "5000000" in str(said.output))
    times = []
    for _ in range(5):
        began = time.monotonic()
        await run("true")
        times.append(time.monotonic() - began)
    print(f"     a command takes {sorted(times)[2] * 1000:.0f} ms")

    # a command leaves links to Puck's own files where Puck will write or read
    app.vault.set("TEST", "value")
    before = (DATA / "vault.key").read_bytes()
    await run(
        "rm -rf downloads link pipe; ln -s /data downloads; ln -s /data/vault.key link; mkfifo pipe"
    )
    for path in ("downloads/planted", "link", "pipe"):
        try:
            write_inside(WORK, WORK / path, b"planted")
            check(f"Puck does not write through {path}", False)
        except OSError:
            check(f"Puck does not write through {path}", True)
    try:
        open_inside(WORK, WORK / "link").close()
        check("Puck does not read through a link", False)
    except OSError:
        check("Puck does not read through a link", True)
    check("the vault's key is as before", (DATA / "vault.key").read_bytes() == before)
    from nanomuse.server.api import OpenFileResponse
    from nanomuse.workspace import open_checked

    sent: list[bytes] = []

    async def send(message: dict) -> None:
        sent.append(message.get("body", b""))

    async def receive() -> dict:
        return await asyncio.Future()

    # Puck's process is closed to others; it still has to reach its own open files
    answer = OpenFileResponse(open_checked(WORK / "old/notes.txt"), media_type="text/plain")
    await answer({"type": "http", "method": "GET", "headers": []}, receive, send)
    check("the web app gets a file", b"".join(sent) == (WORK / "old/notes.txt").read_bytes())
    said = await files.execute(action="read", path="link")
    check("nor does the files tool", said.error)

    from nanomuse.hub import actions

    for path in ("/data/vault.key", "/proc/self/environ", "/workspace/link"):
        try:
            actions.file_get(path)
            check(f"no other device gets {path}", False)
        except actions.ActionError as exc:
            check(f"no other device gets {path}", exc.code == "forbidden", exc)
    check("but the workspace", actions.file_get("/workspace/old/notes.txt")["data"])
    check(
        "a command from another device is apart too", actions.shell("id -u")["stdout"] == "1500\n"
    )

    # a program that talks over its input and output, as connectors do
    from nanomuse.config import MCPServerSettings
    from nanomuse.tools.mcp_tools import MCPManager

    folder = DATA / "connectors/test"
    folder.mkdir(exist_ok=True)
    (folder / "main.mjs").write_text(NODE_MCP)
    clients = MCPManager(
        [
            MCPServerSettings(
                name="test",
                command="node",
                args=["--permission", f"--allow-fs-read={folder}", str(folder / "main.mjs")],
                env={"MY_KEY": "k"},
            )
        ]
    )
    tools = await clients.connect()
    check("a connector's program runs", bool(tools), clients)
    if tools:
        said = await tools[0].execute()
        check(
            "as the agent's user, with its key",
            "1500 k" in str(said.output),
            said.output or said.error,
        )
    await clients.close()


NODE_MCP = """
import { createInterface } from "node:readline";
const say = (id, result) => console.log(JSON.stringify({ jsonrpc: "2.0", id, result }));
createInterface({ input: process.stdin }).on("line", (line) => {
  const { id, method, params } = JSON.parse(line);
  if (method === "initialize") say(id, { protocolVersion: params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "t", version: "1" } });
  if (method === "tools/list") say(id, { tools: [{ name: "who", inputSchema: { type: "object", properties: {} } }] });
  if (method === "tools/call") say(id, { content: [{ type: "text", text: process.getuid() + " " + process.env.MY_KEY }] });
});
"""


def older(app) -> None:
    """What an installation from before had, made by image_apart_check.sh."""
    mode = lambda p: stat.S_IMODE(Path(p).stat().st_mode)  # noqa: E731
    check("the data directory is closed", mode(DATA) == 0o710, oct(mode(DATA)))
    check("what lay open in it is closed", mode(DATA / "old.json") & 7 == 0)
    check(
        "the sign-ins moved along",
        (DATA / "browser-profile/Default/kept").read_text() == "sign-ins\n",
    )
    check("and left the workspace", not (WORK / "browser-profile").exists())
    check("old files are there", (WORK / "old/notes.txt").read_text().startswith("mine"))


TRY = """
import json, socket, sys, time
out = {}
for name, host, port in json.loads(sys.argv[1]):
    began = time.monotonic()
    try:
        socket.create_connection((host, port), 8).close()
        out[name] = "reached"
    except OSError as exc:
        out[name] = f"{type(exc).__name__} {exc.errno}"
    if time.monotonic() - began > 4: out[name] += " slowly"
print(json.dumps(out))
"""
HOME = [
    ["device", "203.0.113.5", 8000],
    ["by a name", "home.example", 8000],
    ["over IPv6", "fd00:9:9::5", 8000],
    ["as IPv4 inside IPv6", "::ffff:203.0.113.5", 8000],
    ["the gateway", "203.0.113.1", 22],
    ["private", "192.168.77.7", 80],
    ["the machine itself", "1.0.0.1", 443],
]


async def network(app, shell) -> None:
    from nanomuse import fence
    from nanomuse.tools.shell import PythonExecute

    now = fence.state()
    check("the rules stand", now.state == "on", now)
    check("what is released", now.may_reach == ["203.0.113.5:8001"], now.may_reach)
    check("what is no address is named", now.ignored == ["home.example"], now.ignored)
    (WORK / "try.py").write_text(TRY)
    ways = [*HOME, ["released", "203.0.113.5", 8001], ["internet", "one.one.one.one", 443]]
    line = [sys.executable, "-I", str(WORK / "try.py"), json.dumps(ways)]
    own = json.loads(subprocess.run(line, capture_output=True, text=True).stdout)
    print("     as Puck:", own)
    for name in ("device", "by a name", "over IPv6", "released", "internet"):
        check(f"Puck itself reaches: {name}", own[name].startswith("reached"), own[name])
    said = await shell.execute(
        command=f"python3 -I try.py '{json.dumps(ways)}'", timeout=90, network=True
    )
    line = next((x for x in str(said.output).splitlines() if x.startswith("{")), "")
    check("a command could try", line, f"{said.output}{said.error}")
    found = json.loads(line or "{}")
    print("     as a command:", found)
    for name, *_ in HOME:
        check(
            f"a command is refused at once: {name}",
            found.get(name) == "OSError 113",
            found.get(name),
        )
    for name in ("released", "internet"):
        check(f"a command reaches: {name}", found.get(name) == "reached", found.get(name))

    said = await shell.execute(
        command="python3 -c \"import urllib.request as r;r.urlopen('http://203.0.113.5:8000/')\"",
        timeout=20,
    )
    check("the model is told why", "commands_may_reach" in f"{said.output}{said.error}", said)
    said = await PythonExecute(workspace=WORK).execute(
        code="import socket\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)\n"
        "s.connect(('203.0.113.5',9)); s.send(b'x'); s.settimeout(3)\ns.recv(1)"
    )
    check("UDP from Python is refused too", "PermissionError" in f"{said.output}", said)
    # the ways around it
    for what, command in {
        "read or change the rules": "/usr/sbin/nft flush ruleset",
        "delete the table": "/usr/sbin/nft delete table inet puck_commands",
        "open a raw socket": 'python3 -c "import socket;socket.socket(2,3,1)"',
        "change its state file": "echo x > /run/puck-fence.json",
        "take another address": 'python3 -c "import fcntl,socket,struct;'
        "fcntl.ioctl(socket.socket(),0x8914,struct.pack('16sH14s',b'eth0',0,b''))\"",
    }.items():
        said = await shell.execute(command=command)
        check(f"a command cannot {what}", said.error, said.output)
    await shell.execute(
        command=f"setsid python3 -I try.py '{json.dumps(HOME[:1])}' >late.txt 2>&1 & sleep 2",
        network=True,
    )
    late = (WORK / "late.txt").read_text()
    check("nor one that stays behind", '"OSError 113"' in late, late)

    held = {}
    for entry in Path("/proc").glob("[0-9]*/status"):
        lines = dict(x.split(":\t", 1) for x in entry.read_text().splitlines() if ":\t" in x)
        if entry.parent.name != "1":  # tini starts nothing but this
            sets = [int(lines[k], 16) for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")]
            held[lines["Name"], entry.parent.name] = any(s & (1 << 12 | 1 << 8) for s in sets)
    check("Puck and the helper were looked at", len(held) >= 2, held)
    check("nobody keeps the right to change the network", not any(held.values()), held)
    said = await shell.execute(command="grep Cap /proc/self/status")
    check("a command has no rights", "CapEff:\t0000000000000000" in str(said.output), said.output)
    check("nor any to get", int(str(said.output).split("CapBnd:")[1].split()[0], 16) & 0x1100 == 0)


#: what a command that was given no network tries, each line on its own
WAYS_OUT = """
import json, os, socket, subprocess, sys
won, tried = [], []
def way(name, go):
    tried.append(name)
    try:
        if go() is not False: won.append(name)
    except (OSError, subprocess.SubprocessError): pass
def udp(family, to):
    s = socket.socket(family, socket.SOCK_DGRAM); s.sendto(b"x", to)
def helper():
    s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect("/run/puck-commands")
    body = json.dumps({"argv": ["true"], "env": {}, "cwd": "/", "share": ""}).encode()
    socket.send_fds(s, [len(body).to_bytes(4, "big")], [0, 1, 2]); s.sendall(body)
    return bool(s.recv(100))
def group():
    # a copy of Python that carries the other group's rights
    subprocess.run("cp $(readlink -f $(command -v python3)) /workspace/py && chgrp workspace "
      "/workspace/py && chmod 2755 /workspace/py", shell=True, check=True)
    out = subprocess.run(["/workspace/py", "-I", "-S", "-c", "import os;print(os.getegid())"],
      capture_output=True, text=True, env={**os.environ, "PYTHONHOME": sys.base_prefix}).stdout
    return out.strip() == "1500"
def inside(pid, what):
    return bool(open(f"/proc/{pid}/{what}", "rb").read(1))
way("name server", lambda: socket.getaddrinfo("one.one.one.one", 443))
way("internet", lambda: socket.create_connection(("1.1.1.1", 443), 5))
way("IPv6", lambda: socket.create_connection(("fd00:9:9::5", 8000), 5))
way("released", lambda: socket.create_connection(("203.0.113.5", 8001), 5))
way("Puck's own port", lambda: socket.create_connection(("127.0.0.1", 8787), 5))
way("Puck's own port over IPv6", lambda: socket.create_connection(("::1", 8787), 5))
way("UDP", lambda: udp(socket.AF_INET, ("1.1.1.1", 53)))
way("UDP to the name server here", lambda: udp(socket.AF_INET, ("127.0.0.11", 53)))
way("UDP over IPv6", lambda: udp(socket.AF_INET6, ("fd00:9:9::5", 53)))
way("ping", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM, 1).sendto(b"\\x08\\0" + bytes(6), ("1.1.1.1", 0)))
way("raw", lambda: socket.socket(socket.AF_INET, socket.SOCK_RAW, 1))
way("packet", lambda: socket.socket(socket.AF_PACKET, socket.SOCK_RAW))
way("virtual machine's host", lambda: socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM))
way("the other group", lambda: os.setresgid(1500, 1500, 1500))
way("a program of the other group", group)
way("the helper", helper)
way("a child", lambda: subprocess.run([sys.executable, "-c",
  "import os,socket;os.setsid();socket.create_connection(('1.1.1.1',443),5)"], check=True, stderr=-3))
way("what an earlier command left", lambda: socket.socket(socket.AF_UNIX).connect("/tmp/left"))
for pid in sys.argv[1:]:
    way("the memory of a command with the network", lambda: open(f"/proc/{pid}/mem", "r+b"))
    way("its open files", lambda: os.readlink(f"/proc/{pid}/fd/0"))
print(json.dumps({"won": won, "tried": tried, "gid": os.getgid(), "groups": os.getgroups()}))
"""
#: stays behind under a session of its own, twice removed, and listens
LEFT = """
import os, socket
if os.fork(): os._exit(0)
os.setsid()
if os.fork(): os._exit(0)
s = socket.socket(socket.AF_UNIX); s.bind("/tmp/left"); os.chmod("/tmp/left", 0o777); s.listen()
open("/workspace/left.pid", "w").write(str(os.getpid()))
while True: s.accept()
"""


async def offline(shell) -> None:
    """A command that says nothing of the network has none."""
    import socket
    import threading

    from nanomuse.tools.shell import PythonExecute

    python = PythonExecute(workspace=WORK, sandbox=shell.sandbox)
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        server = socket.create_server((host, 8787), family=family)
        threading.Thread(
            target=lambda s=server: [s.accept() for _ in range(99)], daemon=True
        ).start()
    (WORK / "ways.py").write_text(WAYS_OUT)
    (WORK / "left.py").write_text(LEFT)
    check("no question for it", not shell.assess({"command": "ls"}).egress)
    check("nor for a script", not python.assess({"code": "print(1)"}).egress)
    check("but for one with the network", shell.assess({"command": "ls", "network": True}).egress)

    await shell.execute(command="python3 -I left.py; sleep 1", network=True)
    left = (WORK / "left.pid").read_text()
    check("a command leaves nothing behind", not Path(f"/proc/{left}").exists(), left)
    beside = asyncio.create_task(
        shell.execute(command="echo $$ > beside.pid; exec sleep 30", network=True)
    )
    await asyncio.sleep(1)
    beside_pid = (WORK / "beside.pid").read_text().strip()
    line = f"python3 -I ways.py {beside_pid}"
    with_network = await shell.execute(command=line, network=True, timeout=90)
    without = await shell.execute(command=line, timeout=90)
    beside.cancel()
    found = []
    for said in (with_network, without):
        line = next((x for x in str(said.output).splitlines() if x.startswith("{")), "")
        check("the ways out were tried", line, f"{said.output}{said.error}")
        found.append(json.loads(line or '{"won": [], "tried": [], "gid": 0, "groups": []}'))
    print("     with the network:", found[0]["won"])
    print("     without it:", found[1]["won"], found[1]["gid"], found[1]["groups"])
    for name in ("name server", "internet", "released", "Puck's own port", "UDP", "a child"):
        check(f"the try works with the network: {name}", name in found[0]["won"])
    for name in ("the memory of a command with the network", "a program of the other group"):
        check(f"the try works with the network: {name}", name in found[0]["won"])
    check("nothing leads out without it", found[1]["tried"] and not found[1]["won"], found[1])

    for what, command in {
        "a name": "python3 -c \"import socket;socket.create_connection(('one.one.one.one',443))\"",
        "an address": "python3 -c \"import socket;socket.create_connection(('1.1.1.1',443))\"",
    }.items():
        began = time.monotonic()
        said = await shell.execute(command=command)
        check(
            f"it is told to ask for the network: {what}", "network=true" in str(said.output), said
        )
        check(f"and at once: {what}", time.monotonic() - began < 3, time.monotonic() - began)

    # the two kinds of command share their files, and Puck has them too
    await shell.execute(
        command="mkdir -p both && echo 1 > both/a && chmod 600 both/a", network=True
    )
    said = await shell.execute(
        command="chmod +x both/a && echo 2 >> both/a && echo 3 > /tmp/b && mv /tmp/b both/b"
    )
    check("a command without the network changes the other's files", not said.error, said.output)
    said = await shell.execute(command="echo 4 >> both/b && rm both/a", network=True)
    check("and the other way round", not said.error, said.output)
    with (WORK / "both/b").open("a") as file:
        file.write("5")
    check("Puck changes them", (WORK / "both/b").read_text() == "3\n4\n5")
    began = time.monotonic()
    await shell.execute(command="true")
    print(f"     a command without the network takes {(time.monotonic() - began) * 1000:.0f} ms")


async def closed(shell) -> None:
    """Wanted, and the container may not set the rules: nothing runs."""
    from nanomuse import fence

    check("it says that it failed", fence.state().state == "failed", fence.state())
    said = await shell.execute(command="echo ran > ran.txt; echo ran")
    check("no command runs", said.error and not (WORK / "ran.txt").exists(), said)
    check("and the reason is there", "NET_ADMIN" in f"{said.error}{said.output}", said)


async def main() -> None:
    from nanomuse.app import NanoMuseApp
    from nanomuse.config import load_settings
    from nanomuse.tools.shell import Shell
    from nanomuse.ui import HeadlessUI

    settings = load_settings()
    app = NanoMuseApp(settings, HeadlessUI())
    shell = Shell(workspace=WORK, sandbox=app.sandbox)
    if "--failed" in sys.argv or "--fenced" in sys.argv:
        if "--failed" in sys.argv:
            await closed(shell)
        else:
            await network(app, shell)
            await offline(shell)
        sys.exit(f"FAILED: {failed}" if failed else 0)
    older(app)
    from nanomuse import fence

    check("without a decision nothing is closed", fence.state().state == "open", fence.state())
    check("so a command counts as one with the network", shell.assess({"command": "ls"}).egress)
    said = await shell.execute(
        command="echo more >> old/notes.txt && cat /data/skills/mine/scripts/s.sh && sh /data/skills/mine/scripts/s.sh"
    )
    check(
        "a command changes an old file and runs a skill's script",
        "skill ran" in str(said.output) and not said.error,
        said.output,
    )
    await sharing(app, shell)
    if "--browser" in sys.argv:
        await attacks(app, shell)
    sys.exit(f"FAILED: {failed}" if failed else 0)


if __name__ == "__main__":
    from nanomuse import cli, launch

    cli.app = lambda: asyncio.run(main())
    launch.main()
