"""A command on the person's computer, kept away from what is closed.

A pattern in the text of a command says nothing about what a script inside it reads. On Linux
`bubblewrap <https://github.com/containers/bubblewrap>`_ gives each command a view of the
computer in which the closed places are empty: the stores of passwords and keys, the app's own
folders, the sockets through which it could type into another window or drive another program.
The rest is as the person has it, and the network is there. What runs by itself at the next
sign-in can be read and not changed.

The agent's own box (:mod:`nanomuse.sandbox`) is the other way round: nothing is there but the
workspace. That fits a server and not a computer on which Puck is asked to work with the
person's files.

Where there is no such box (Windows, macOS, a kernel that does not let an ordinary program make
one) nothing here pretends to one: :meth:`Box.works` says no, and the helper asks about every
command at every level.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import select
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from shutil import which
from typing import Any, TypeVar

from nanomuse.helper.rules import Closed, startup_places
from nanomuse.logger import logger
from nanomuse.permissions import is_secret_place
from nanomuse.tools.shell import scrubbed_env

T = TypeVar("T")

#: programs are looked up here and not in ``PATH``, which may name folders a command can write to
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"

#: how long the search for keys in the home folder may take, and how much it may find
_SEARCH_S = 1.0
_MASKS_MAX = 1500
_SKIP = frozenset(
    ".cache .git .venv venv node_modules site-packages __pycache__ Trash containers Steam "
    "flatpak target dist build".split()
)
#: what is known to hold keys, sign-ins or a way into the session; the search finds the rest
_KNOWN = (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker/config.json", ".netrc", ".pgpass",
    ".git-credentials", ".npmrc", ".pypirc", ".password-store", ".config/gcloud", ".config/gh",
    ".config/op", ".config/rclone", ".local/share/keyrings", ".local/share/kwalletd",
    ".Xauthority", ".ICEauthority", ".screen",
)  # fmt: skip
_BROWSERS = (
    ".mozilla/firefox/*", ".config/mozilla/firefox/*", ".thunderbird/*", ".librewolf/*",
    ".config/google-chrome/*", ".config/google-chrome/*/Network",
    ".config/chromium/*", ".config/chromium/*/Network",
    ".config/BraveSoftware/Brave-Browser/*", ".config/microsoft-edge/*", ".config/vivaldi/*",
    "snap/firefox/common/.mozilla/firefox/*", "snap/chromium/common/chromium/*",
    ".var/app/org.mozilla.firefox/.mozilla/firefox/*",
    ".var/app/org.mozilla.firefox/config/mozilla/firefox/*",
    ".var/app/org.mozilla.thunderbird/.thunderbird/*",
    ".var/app/com.google.Chrome/config/google-chrome/*",
    ".var/app/org.chromium.Chromium/config/chromium/*",
)  # fmt: skip
_BROWSER_FILES = (
    "cookies.sqlite", "logins.json", "key3.db", "key4.db", "Cookies", "Cookies-journal",
    "Login Data", "Login Data For Account",
)  # fmt: skip
#: other programs' ways in, outside the home folder
_SOCKETS = (
    "/run/docker.sock", "/run/podman", "/run/containerd", "/run/libvirt", "/run/screen",
    "/run/dbus/system_bus_socket", "/run/user", "/tmp/.X11-unix", "/tmp/.ICE-unix",
)  # fmt: skip
_SESSION_ENV = frozenset(
    "DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET XAUTHORITY DBUS_SESSION_BUS_ADDRESS "
    "DBUS_SYSTEM_BUS_ADDRESS XDG_RUNTIME_DIR TMUX STY AT_SPI_BUS_ADDRESS SESSION_MANAGER".split()
)


def _found_keys(start: Path, until: float, found: set[Path]) -> None:
    """The key files below a folder, nearest first, as far as the time reaches."""
    row = [start]
    while row and time.monotonic() < until and len(found) < _MASKS_MAX:
        below: list[Path] = []
        for folder in row:
            if time.monotonic() > until or len(found) >= _MASKS_MAX:
                return
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if is_secret_place(entry.path):
                            found.add(Path(entry.path))
                        elif entry.name not in _SKIP and entry.is_dir(follow_symlinks=False):
                            below.append(Path(entry.path))
            except OSError:
                continue
        row = below


def _sockets_in(folder: Path) -> list[Path]:
    """Sockets in a folder everybody writes to, and one level down (``ssh-…``, ``tmux-…``)."""
    found: list[Path] = []

    def look(where: Path, deeper: bool) -> None:
        try:
            with os.scandir(where) as entries:
                for entry in entries:
                    mode = entry.stat(follow_symlinks=False).st_mode
                    if stat.S_ISSOCK(mode):
                        found.append(Path(entry.path))
                    elif deeper and stat.S_ISDIR(mode):
                        look(Path(entry.path), False)
        except OSError:
            pass

    look(folder, True)
    return found


# ---------------------------------------------------------------------- one more lock
def _libc() -> Any:
    return ctypes.CDLL(None, use_errno=True)


def _landlock_version() -> int:
    try:
        return int(_libc().syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1)))
    except (OSError, AttributeError):
        return -1


def _named_ways_in() -> bool:
    """Whether the display or a message bus listens under a name without a file. Such a socket
    cannot be hidden by hiding files."""
    try:
        with open("/proc/net/unix", encoding="utf-8", errors="replace") as fh:
            return any("@/tmp/.X11-unix/" in line or "@/tmp/dbus-" in line for line in fh)
    except OSError:
        return True


def _keep_to_itself() -> bool:
    """Take the way to sockets without a file from this thread and all it starts (Landlock,
    Linux 6.12). For the rest of the thread's life, which is why :func:`_in_own_thread`."""
    libc = _libc()
    wanted = (ctypes.c_uint64 * 3)(0, 0, 1)  # no files, no ports, scope: abstract sockets
    fd = libc.syscall(444, ctypes.byref(wanted), ctypes.c_size_t(24), ctypes.c_uint32(0))
    if fd < 0:
        return False
    try:
        return libc.prctl(38, 1, 0, 0, 0) == 0 and libc.syscall(446, fd, ctypes.c_uint32(0)) == 0
    finally:
        os.close(fd)


def _in_own_thread(work: Callable[[], T]) -> T:
    done: list[T] = []
    failed: list[BaseException] = []

    def run() -> None:
        try:
            done.append(work())
        except BaseException as exc:  # noqa: BLE001 - handed to the caller below
            failed.append(exc)

    thread = threading.Thread(target=run, name="helper-command", daemon=True)
    thread.start()
    thread.join()
    if failed:
        raise failed[0]
    return done[0]


class Box:
    def __init__(self, closed: Closed, home: Path | None = None):
        self.closed = closed
        self.home = Path(os.path.realpath(home or Path.home()))
        self.program = (
            which("bwrap", path=SYSTEM_PATH) if sys.platform.startswith("linux") else None
        )
        self.why = ""
        self._works: bool | None = None
        self._lock = threading.Lock()
        self._lives: set[Life] = set()
        self._stopped = False

    # ------------------------------------------------------------------ does it hold
    def works(self) -> bool:
        """Tried out once, with a command that looks for what must not be there."""
        with self._lock:
            if self._works is None:
                self._works = self._try()
                if not self._works:
                    logger.info("no box for commands here ({}): each is asked about", self.why)
            return self._works

    def _try(self) -> bool:
        if self.program is None:
            self.why = "bubblewrap is not there"
            return False
        self._scoped = _landlock_version() >= 6
        if not self._scoped and _named_ways_in():
            self.why = "the display cannot be kept from a command on this kernel"
            return False
        try:
            argv = self.wrap(["/bin/sh", "-c", 'test ! -S "$0" && echo held', "/run/user"])
            done = self.run(
                lambda: subprocess.run(
                    argv, capture_output=True, timeout=20, env=self.env(), check=False
                )
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self.why = str(exc)
            return False
        if done.returncode != 0 or done.stdout.strip() != b"held":
            self.why = done.stderr.decode(errors="replace").strip()[:200] or "it did not start"
            return False
        return True

    def run(self, work: Callable[[], T]) -> T:
        """Do ``work``, which starts one command, so that the lock is on the command and not on
        the helper."""

        def locked() -> T:
            if self._scoped and not _keep_to_itself():
                raise OSError("the command could not be kept from the display")
            return work()

        return _in_own_thread(locked)

    _scoped = False

    # ------------------------------------------------------------------ the view
    def env(self) -> dict[str, str]:
        return {k: v for k, v in scrubbed_env().items() if k not in _SESSION_ENV}

    def _hidden(self, cwd: Path) -> list[Path]:
        found = {self.home / name for name in _KNOWN}
        for pattern in _BROWSERS:
            for profile in self.home.glob(pattern):
                found |= {profile / name for name in _BROWSER_FILES}
        found |= set(self.closed.places)
        found |= {Path(p) for p in _SOCKETS}
        found |= set(_sockets_in(Path("/tmp")))
        for name in ("SSH_AUTH_SOCK", "XAUTHORITY"):
            if os.environ.get(name):
                found.add(Path(os.environ[name]))
        until = time.monotonic() + _SEARCH_S
        if cwd != self.home:
            _found_keys(cwd, until - _SEARCH_S / 2, found)
        _found_keys(self.home, until, found)
        return _outermost(Path(os.path.realpath(p)) for p in found if os.path.lexists(p))

    def wrap(
        self,
        argv: list[str],
        cwd: Path | None = None,
        *,
        held: Iterable[Path] = (),
        life: Life | None = None,
    ) -> list[str]:
        """``argv`` in the box. ``held`` are files that stay as they are, and ``life`` hears
        when everything in the box is over."""
        cwd = cwd or self.home
        assert self.program is not None
        out = [
            self.program, "--bind", "/", "/", "--dev", "/dev", "--unshare-pid",
            "--proc", "/proc", "--die-with-parent", "--new-session",
        ]  # fmt: skip
        # The folder an own place lies in cannot be moved away from under it.
        for place in self.closed.places:
            for above in reversed(place.parents):
                if self.home in above.parents and above.is_dir() and above.name != ".local":
                    if above != self.home / ".local" / "share":
                        out += ["--bind", str(above), str(above)]
        if life is not None:
            out += ["--info-fd", str(life.fd)]
        for place in (*startup_places(self.home), *held):
            real = Path(os.path.realpath(place))
            if real.exists():
                out += ["--ro-bind", str(real), str(real)]
        for place in self._hidden(cwd):
            if place.is_dir():
                out += ["--tmpfs", str(place), "--remount-ro", str(place)]
            elif place.exists():
                out += ["--ro-bind", "/dev/null", str(place)]
        return [*out, "--chdir", str(cwd), "--", *argv]

    # ------------------------------------------------------------------ its end
    @contextlib.contextmanager
    def life(self) -> Iterator[Life]:
        """Follow one command. Afterwards everything it started is over too: what it left in the
        background, and what was still there when its time ran out."""
        one = Life()
        with self._lock:
            if self._stopped:
                one.close()
                raise OSError("the helper is ending")
            self._lives.add(one)
        try:
            yield one
        finally:
            one.close()
            with self._lock:
                self._lives.discard(one)

    def stop(self) -> None:
        """End the commands that run, and start none any more."""
        with self._lock:
            self._stopped = True
            for one in self._lives:
                one.kill()


class Life:
    """The first process of a box. When it is over, the system has ended all the others in it."""

    def __init__(self) -> None:
        self._read, self.fd = os.pipe()
        self._process = -1
        self._kill = False
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._find, name="helper-life", daemon=True)
        self._reader.start()

    def _find(self) -> None:
        said = b""
        while True:
            more = os.read(self._read, 4096)
            said += more
            if not more or b"}" in said:
                break
        if sys.platform == "linux":
            try:
                pid = int(json.loads(said)["child-pid"])
                with self._lock:
                    self._process = os.pidfd_open(pid)
                    if self._kill:
                        self._end()
            except (OSError, ValueError, KeyError, TypeError):
                return  # it did not start, or is over already

    def _end(self) -> None:
        if sys.platform == "linux" and self._process >= 0:
            with contextlib.suppress(OSError):
                signal.pidfd_send_signal(self._process, signal.SIGKILL)

    def kill(self) -> None:
        with self._lock:
            self._kill = True
            self._end()

    def close(self) -> None:
        os.close(self.fd)  # the reader's end comes with it at the latest
        self._reader.join()
        os.close(self._read)
        if self._process < 0:
            return
        self._end()
        if sys.platform == "linux":
            ready = select.poll()
            ready.register(self._process, select.POLLIN)
            if not ready.poll(10_000):
                logger.error("a command could not be ended within ten seconds")
        os.close(self._process)
        self._process = -1


def _outermost(paths: Iterable[Path]) -> list[Path]:
    kept: list[Path] = []
    for path in sorted(set(paths)):
        if not any(k in path.parents for k in kept):
            kept.append(path)
    return kept


__all__ = ["SYSTEM_PATH", "Box", "Life"]
