"""Commands under a user of their own, in the container.

A command the agent runs could otherwise do whatever Puck can: read the vault's key, the
browser's profile, the memory of the browser while a password stands in a page. With two users
the kernel keeps them apart.

Three small roles, all in this file:

- the **helper** (``serve``) is started by :mod:`nanomuse.launch` while that is still root, with
  an empty environment. It listens on a socket, answers Puck alone (the kernel names the caller),
  and can do one thing: start a program as the agent's user, and stop it.
- the **stand-in** (``run``) takes a command's place among Puck's child processes. It hands its
  own input, output and environment to the helper, passes signals on and ends as the command
  ended. When it is killed, the helper stops the command and what it started.
- inside Puck, :func:`wrap` puts the stand-in in front of a command line, and :func:`prepare`
  sets the permissions of the shared and the private folders at every start.

Outside the container nothing here is active. There is no way back to Puck's user when the
helper fails: the command fails.

A command that says nothing of the network runs without it, where the rules for that are set
(nanomuse/fence.py): same user, another group, and the kernel refuses whatever that group sends.
The group also keeps it out of the processes that have the network: one may look into another
only when user and group are the same. So that no command leaves one behind that would carry
something out for a later command, what a command started ends with it.

Only the standard library is imported, because the helper is root and the stand-in starts with
every command.
"""

from __future__ import annotations

import json
import os
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SOCKET = "/run/puck-commands"
#: the group that Puck and the agent's user share; it owns the workspace
GROUP = "workspace"
#: the group of a command without the network
OFFLINE = "offline"
MAX_REQUEST = 16 * 1024 * 1024
GRACE_S = 0.5
SHARE_TIMEOUT_S = 20.0
_FORWARD = (1, 2, 15)  # hangup, interrupt, terminate
#: folders in the data directory that commands need: programs of connectors, scripts of skills
PROGRAMS, SKILLS = "connectors", "skills"

_on = False
_offline = False
_profile: Path | None = None
_open: tuple[Path, ...] = ()


def on() -> bool:
    """Whether commands run as another user here."""
    return _on


def browser_profile() -> Path | None:
    """Where the browser's profile lies when commands are apart; ``None`` otherwise."""
    return _profile


def cuts_network() -> bool:
    """Whether a command can be run without the network here."""
    return _offline


def wrap(argv: list[str], share: Path | None = None, network: bool = True) -> list[str]:
    """The command line that runs ``argv`` as the agent's user. ``share``: a folder in which
    Puck gets access to what the command made without it. ``network``: False takes it away,
    where :func:`cuts_network`."""
    if not _on:
        return argv
    extra = ["--share", str(share)] if share is not None else []
    if _offline and not network:
        extra = ["--offline", *extra]
    return [*_python(), "run", *extra, "--", *argv]


def _python() -> list[str]:
    return [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve())]


# ------------------------------------------------------------------ at the start, still root
def start(agent: str, puck: str, refused: str = "", offline: int = 0) -> None:
    """Start the helper. Call as root; from here on :func:`wrap` is active. ``refused``: why
    it is to start no command at all (nanomuse/fence.py). ``offline``: the group the kernel
    refuses the network, 0 when there is none."""
    global _on, _offline
    if sys.platform == "linux":
        import pwd

        them, us = pwd.getpwnam(agent), pwd.getpwnam(puck)
        if 0 in (them.pw_uid, them.pw_gid) or them.pw_uid == us.pw_uid:
            raise SystemExit("nanomuse: the commands need an ordinary user other than Puck's")
        # the helper ends when this process does: it holds the other end of `alive`
        alive_r, alive_w = os.pipe()
        ready_r, ready_w = os.pipe()
        request = {
            "socket": SOCKET,
            "puck_uid": us.pw_uid,
            "puck_home": us.pw_dir,
            "uid": them.pw_uid,
            "gid": them.pw_gid,
            "home": them.pw_dir,
            "name": agent,
            "refused": refused,
            "offline": offline,
            "alive": alive_r,
            "ready": ready_w,
        }
        subprocess.Popen(
            [*_python(), "serve", json.dumps(request)],
            env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
            cwd="/",
            stdin=subprocess.DEVNULL,
            pass_fds=(alive_r, ready_w),
            start_new_session=True,
        )
        os.close(alive_r)
        os.close(ready_w)
        if os.read(ready_r, 1) != b"1":
            raise SystemExit("nanomuse: the helper that runs commands did not start")
        os.close(ready_r)
        _on, _offline = True, bool(offline)
    else:
        raise SystemExit("nanomuse: commands get a user of their own on Linux only")


def peer(conn: socket.socket) -> int:
    """The user at the other end, as the kernel knows it."""
    option = getattr(socket, "SO_PEERCRED")  # noqa: B009 - Linux only
    raw = conn.getsockopt(socket.SOL_SOCKET, option, 12)
    return int(struct.unpack("3i", raw)[1])


if sys.platform == "linux":  # users, signals and descriptors as only Linux has them
    # ------------------------------------------------------------------ the helper (root)
    def _serve(cfg: dict[str, Any]) -> None:
        try:
            os.unlink(cfg["socket"])
        except FileNotFoundError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        os.umask(0o111)  # anyone may knock; who it is, the kernel says
        server.bind(cfg["socket"])
        os.umask(0o077)
        server.listen(64)
        signal.signal(signal.SIGCHLD, signal.SIG_IGN)
        os.write(cfg["ready"], b"1")
        os.close(cfg["ready"])
        poll = select.poll()
        poll.register(server, select.POLLIN)
        poll.register(cfg["alive"], select.POLLIN)
        while True:
            for fd, _ in poll.poll():
                if fd == cfg["alive"]:
                    return
                try:
                    conn, _ = server.accept()
                except OSError:
                    continue
                if peer(conn) == cfg["puck_uid"]:
                    try:
                        child = os.fork() == 0
                    except OSError:
                        child = False  # out of processes: the stand-in sees the line closed
                    if child:
                        code = 1
                        try:
                            server.close()
                            os.close(cfg["alive"])
                            _handle(conn, cfg)
                            code = 0
                        finally:
                            os._exit(code)
                conn.close()

    def _read_exactly(conn: socket.socket, size: int) -> bytes:
        data = b""
        while len(data) < size:
            piece = conn.recv(min(size - len(data), 1 << 20))
            if not piece:
                raise EOFError
            data += piece
        return data

    def _handle(conn: socket.socket, cfg: dict[str, Any]) -> None:
        """One command: start it, wait for it or for its stand-in to go, say how it ended."""
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        head, fds, _, _ = socket.recv_fds(conn, 4, 3)
        size = struct.unpack("!I", head + _read_exactly(conn, 4 - len(head)))[0]
        if len(fds) != 3 or size > MAX_REQUEST:
            return
        request = json.loads(_read_exactly(conn, size))
        if cfg.get("refused"):
            for fd in fds:
                os.close(fd)
            conn.sendall(json.dumps({"code": 126, "problem": cfg["refused"]}).encode() + b"\n")
            return
        if cfg["offline"]:
            _prctl(36)  # PR_SET_CHILD_SUBREAPER: what loses its parent becomes a child of ours
        said_r, said_w = os.pipe()
        pid = _fork_as_agent(cfg, offline=bool(request.get("offline")))
        if pid == 0:
            code = 127
            try:
                _become_command(request, fds, cfg)
            except OSError as exc:
                code = 127 if isinstance(exc, FileNotFoundError) else 126
                os.write(said_w, f"{exc.strerror}: {request['argv'][0]}".encode("utf-8", "replace"))
            finally:
                os._exit(code)
        os.close(said_w)
        for fd in fds:
            os.close(fd)
        ended = _watch(conn, pid)
        if cfg["offline"]:
            _end_the_rest()
        if ended is None:
            return
        with os.fdopen(said_r, "rb") as pipe:
            problem = pipe.read(4000).decode("utf-8", "replace")
        if request.get("share"):
            _share(str(request["share"]), cfg)
        conn.sendall(json.dumps({"code": ended, "problem": problem}).encode() + b"\n")

    def _prctl(option: int) -> None:
        if _libc.prctl(option, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl")

    def _end_the_rest() -> None:
        """End whatever the command started that outlived it, also what left its session."""
        while True:
            left = _children(os.getpid())
            for number in left:
                os.kill(number, signal.SIGKILL)  # not waited for yet, so the number is its own
            try:
                # the children of one that ended are ours now: go on until there are none
                if not os.waitpid(-1, 0 if left else os.WNOHANG)[0]:
                    time.sleep(0.01)
            except ChildProcessError:
                return

    def _children(parent: int) -> list[int]:
        found = []
        for name in os.listdir("/proc"):
            if name.isdigit():
                try:
                    with open(f"/proc/{name}/stat", "rb") as file:
                        line = file.read()
                except OSError:
                    continue
                if int(line[line.rindex(b")") + 2 :].split()[1]) == parent:
                    found.append(int(name))
        return found

    def _fork_as_agent(cfg: dict[str, Any], offline: bool = False) -> int:
        """Fork; the child has given root up for good and leads a session of its own."""
        pid = os.fork()
        if pid == 0:
            try:
                os.setsid()
                gid = cfg["gid"]
                if offline:
                    # without the network, or not at all
                    gid = cfg["offline"] or os._exit(126)
                    _prctl(38)  # PR_SET_NO_NEW_PRIVS: no program with the setgid bit leads back
                os.setgroups([cfg["gid"]] if offline else [])
                os.setresgid(gid, gid, gid)
                os.setresuid(cfg["uid"], cfg["uid"], cfg["uid"])
                if set(os.getresuid()) != {cfg["uid"]} or set(os.getresgid()) != {gid}:
                    os._exit(126)
            except BaseException:
                os._exit(126)
        return pid

    def _become_command(request: dict[str, Any], fds: list[int], cfg: dict[str, Any]) -> None:
        os.umask(0o002)  # what it makes in the workspace, Puck can change too
        env = dict(request["env"])
        if env.get("HOME") in (None, "", cfg["puck_home"]):
            env["HOME"] = cfg["home"]
        env["USER"] = env["LOGNAME"] = cfg["name"]
        os.chdir(request["cwd"])
        # first out of the way of 0, 1 and 2, then into place
        high = [os.dup(fd) for fd in fds]
        while min(high) < 3:
            high = [os.dup(fd) for fd in high]
        for target, fd in enumerate(high):
            os.dup2(fd, target)
        for sig in (signal.SIGPIPE, signal.SIGXFSZ):
            signal.signal(sig, signal.SIG_DFL)
        argv = [os.fsencode(a) for a in request["argv"]]
        os.execvpe(argv[0], argv, {os.fsencode(k): os.fsencode(v) for k, v in env.items()})

    def _watch(conn: socket.socket, pid: int) -> int | None:
        """Wait for the command. ``None``: the stand-in went first, and the command with it."""
        ended = os.pidfd_open(pid)
        poll = select.poll()
        poll.register(ended, select.POLLIN)
        poll.register(conn, select.POLLIN)
        while True:
            ready = [fd for fd, _ in poll.poll()]
            if ended in ready:
                return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            try:
                wanted = conn.recv(1)
            except OSError:
                wanted = b""
            if wanted and wanted[0] in _FORWARD:
                _signal_group(pid, wanted[0])
            elif not wanted:
                _signal_group(pid, signal.SIGTERM)
                only = select.poll()
                only.register(ended, select.POLLIN)
                only.poll(GRACE_S * 1000)
                # not reaped yet, so the number still names this group and no other
                _signal_group(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                return None

    def _signal_group(pid: int, number: int) -> None:
        try:
            os.killpg(pid, number)
        except (ProcessLookupError, PermissionError):
            # no group: still on its way to a session of its own
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass

    def _open_up(folder: str) -> list[list[str]]:
        """The ``find`` calls that give the group what the owner has below ``folder``."""
        find = ["find", folder, "-xdev", "-user", str(os.getuid())]
        return [
            [*find, "-type", "d", "!", "-perm", "-2070", "-exec", "chmod", "g+rwxs", "{}", "+"],
            [*find, "-type", "f", "!", "-perm", "-060", "-exec", "chmod", "g+rwX", "{}", "+"],
        ]

    def _share(folder: str, cfg: dict[str, Any]) -> None:
        """As the agent's user: let Puck change what a command left in the workspace, also where
        the command chose narrower permissions."""
        pid = _fork_as_agent(cfg)
        if pid == 0:
            try:
                find = ["find", folder, "-xdev", "-user", str(cfg["uid"]), "!", "-type", "l"]
                # moved there from a folder that gave it the group of a command without network
                strays = [*find, "-group", str(cfg["offline"]), "-exec", "chgrp", str(cfg["gid"])]
                for call in [
                    *([[*strays, "{}", "+"]] if cfg["offline"] else []),
                    *_open_up(folder),
                ]:
                    subprocess.run(
                        call,
                        env={"PATH": "/usr/bin:/bin"},
                        cwd="/",
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=SHARE_TIMEOUT_S,
                    )
            finally:
                os._exit(0)
        os.waitpid(pid, 0)

    # ------------------------------------------------------------------ the stand-in (Puck's user)
    def _run(args: list[str]) -> int:
        share, offline = "", args[:1] == ["--offline"]
        if offline:
            args = args[1:]
        if args[:1] == ["--share"]:
            share, args = args[1], args[2:]
        argv = args[1:]
        for fd in (0, 1, 2):
            try:
                # a program that opens /dev/stdout opens this pipe anew, as another user
                if stat.S_ISFIFO(os.fstat(fd).st_mode):
                    os.fchmod(fd, 0o666)
            except OSError:
                pass
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(SOCKET)
            if peer(conn) != 0:
                raise ConnectionError("another program answers in the helper's place")
            request = {"argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "share": share}
            body = json.dumps({**request, "offline": offline}).encode()
            socket.send_fds(conn, [struct.pack("!I", len(body))], [0, 1, 2])
            conn.sendall(body)
        except OSError as exc:
            print(f"the command could not be started: {exc}", file=sys.stderr)
            return 126
        # the command holds them now; the reader at the other end waits for its end, not for ours
        null = os.open(os.devnull, os.O_RDWR)
        errors = os.dup(2)
        for fd in (0, 1):
            os.dup2(null, fd)
        os.dup2(null, 2)

        def forward(number: int, _: Any) -> None:
            try:
                conn.send(bytes([number]))
            except OSError:
                pass

        for number in _FORWARD:
            signal.signal(number, forward)
        answer = b""
        while not answer.endswith(b"\n"):
            try:
                piece = conn.recv(8192)
            except OSError:
                piece = b""
            if not piece:
                os.write(errors, b"the helper that runs commands is gone\n")
                return 126
            answer += piece
        end = json.loads(answer)
        if end["problem"]:
            os.write(errors, (end["problem"] + "\n").encode("utf-8", "replace"))
        code = int(end["code"])
        if code < 0:
            signal.signal(-code, signal.SIG_DFL) if -code not in (9, 19) else None
            os.kill(os.getpid(), -code)
            signal.pause()
        return code


# ------------------------------------------------------------------ inside Puck
def prepare(data_dir: Path, workspace: Path, skills: Path) -> list[str]:
    """Set who may read what, at every start: only what is not right yet is changed, so it can
    run any number of times and brings an installation from before along. Returns what could
    not be done, for the log."""
    global _profile, _open
    trouble: list[str] = []
    if not _on:
        return trouble
    if sys.platform == "linux":
        import grp

        group = grp.getgrnam(GROUP).gr_gid
        data_dir, workspace = data_dir.resolve(), workspace.resolve()
        _open = (workspace, Path("/home/agent"), Path("/tmp"))
        for folder in (data_dir, workspace, data_dir / PROGRAMS):
            folder.mkdir(parents=True, exist_ok=True)
        try:
            _profile = _own_profile(data_dir, workspace)
        except OSError as exc:
            _profile = data_dir / "browser-profile"
            trouble.append(f"the browser's sign-ins stayed in the workspace: {exc}")
        # In the data directory a command may pass through to the two folders it needs, and not
        # look around. Everything else there is closed to it, whatever it was before.
        shared = {data_dir / PROGRAMS, skills.resolve()}
        try:
            for entry in data_dir.iterdir():
                if not entry.is_symlink() and entry not in shared and entry.stat().st_mode & 0o007:
                    entry.chmod(stat.S_IMODE(entry.stat().st_mode) & ~0o007)
            os.chown(data_dir, -1, group)
            data_dir.chmod(0o710)
        except OSError as exc:
            # never go on with the vault open to the agent
            raise SystemExit(
                f"nanomuse: cannot close {data_dir} to the agent's commands: {exc}"
            ) from exc
        Path.home().chmod(0o700)
        for folder in (workspace, data_dir / PROGRAMS):
            find = ["find", str(folder), "-xdev", "-user", str(os.getuid())]
            calls = [
                [*find, "!", "-type", "l", "!", "-group", str(group), "-exec", "chgrp", GROUP]
                + ["{}", "+"],
                *_open_up(str(folder)),
            ]
            for call in calls:
                done = subprocess.run(
                    call, stdin=subprocess.DEVNULL, capture_output=True, text=True
                )
                if done.returncode:
                    trouble.append(done.stderr.strip()[-300:])
            if not os.access(folder, os.W_OK) or folder.stat().st_gid != group:
                trouble.append(f"{folder} belongs to another user: commands may not write there")
        readable(skills)
    return trouble


def closed(path: Path) -> bool:
    """Whether a file is one the commands may not have, so that no other device gets it through
    Puck either: here only what the workspace, the agent's home and temporary folders hold is
    open. ``path`` has its links resolved."""
    if not _on:
        return False
    return not any(path == top or top in path.parents for top in _open)


def open_folder() -> str | None:
    """Where another device starts to look around; ``None``: the home folder, as ever."""
    return str(_open[0]) if _on and _open else None


def _own_profile(data_dir: Path, workspace: Path) -> Path:
    """The browser's profile, out of the workspace: there a command could put another one in
    its place. An existing one is moved once, before the first command runs."""
    new, old, draft = (
        data_dir / "browser-profile",
        workspace / "browser-profile",
        data_dir / "browser-profile.moving",
    )
    if not new.exists():
        import shutil

        shutil.rmtree(draft, ignore_errors=True)
        if old.is_dir() and not old.is_symlink():
            shutil.copytree(old, draft, symlinks=True)
            draft.chmod(0o700)
            draft.rename(new)
            shutil.rmtree(old, ignore_errors=True)
        else:
            new.mkdir(mode=0o700)
    new.chmod(0o700)
    return new


def readable(folder: Path) -> None:
    """Let commands read a folder of Puck's, and not write to it."""
    if not _on or not folder.is_dir():
        return
    if sys.platform == "linux":
        import grp

        group = grp.getgrnam(GROUP).gr_gid
        for root, dirs, files in os.walk(folder):
            for path in (Path(root), *(Path(root, name) for name in (*files, *dirs))):
                try:
                    info = path.lstat()
                    if stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid():
                        continue
                    mode = stat.S_IMODE(info.st_mode)
                    wanted = mode & ~0o027 | (0o050 if stat.S_ISDIR(info.st_mode) else 0o040)
                    if stat.S_ISREG(info.st_mode) and mode & 0o100:
                        wanted |= 0o010
                    if info.st_gid != group:
                        os.chown(path, -1, group)
                    if wanted != mode:
                        path.chmod(wanted)
                except OSError:
                    continue


def let_read(path: Path) -> None:
    """Let commands read one file that was made for Puck alone."""
    if _on:
        path.chmod(0o640)


if __name__ == "__main__" and sys.platform == "linux":
    if sys.argv[1] == "serve":
        import ctypes  # not for the stand-in, which starts with every command

        _libc = ctypes.CDLL(None, use_errno=True)
        _serve(json.loads(sys.argv[2]))
    else:
        sys.exit(_run(sys.argv[2:]))
