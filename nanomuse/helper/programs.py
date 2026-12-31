"""What a person starts by its name: their programs, their menu, and what Python runs each time.

A command in the box (:mod:`nanomuse.helper.box`) may write to the home folder, and so to
``~/.local/bin``. A file there called ``ls`` is run instead of the system's the next time
somebody types ``ls``, outside the box. Asking about every program would make installing one
tedious, so only what takes the place of something is looked at: a file that covers or replaces
a program or a menu entry, Python files that run at each start, and the launchers of this app.

``file.put`` asks about these each time (:func:`Programs.in_the_way`). For a command nothing can
be said beforehand, so the state from before is kept and compared when it has ended, with
everything it started: what is new goes to the copies, what was replaced comes back.

Commands may overlap. They share the state from before the first of them, and each one looks
when it ends. The state lies on disk in the helper's folder, so that the look is made up for
when the helper itself was ended in between.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nanomuse.helper.rules import Closed, startup_places
from nanomuse.logger import logger
from nanomuse.private import keep_private

#: where programs of the system lie, beside what ``PATH`` names outside the home folder
SYSTEM_PROGRAMS = (
    "/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin",
    "/usr/local/games", "/usr/games", "/snap/bin", "/var/lib/flatpak/exports/bin",
    "/opt/homebrew/bin",
)  # fmt: skip
#: the same for menu entries, beside ``XDG_DATA_DIRS``
SYSTEM_MENUS = (
    "/usr/local/share/applications", "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications", "/var/lib/snapd/desktop/applications",
)  # fmt: skip
#: a file up to this size is copied before a command and can be put back; a larger one is held in
#: place instead, so that the command cannot change it
_COPIED = 1_000_000
_COPIED_ALL = 64_000_000
_ENTRIES_MAX = 5000
#: how long it is remembered that a command took a program away
_GONE_DAYS = 30
_CUSTOMIZE = re.compile(r"^(?:user|site)customize(?:\.|$)")


@dataclass
class Entry:
    kind: str  # startup | program | menu | python
    link: str | None = None
    #: which file it is and when it was last changed; the last number cannot be set by a program
    sign: list[int] = field(default_factory=list)
    sha: str = ""
    mode: int = 0
    #: it cannot be changed from inside the box
    held: bool = False
    #: a launcher of this app: put back even if it is only taken away
    own: bool = False
    #: a ``.pth`` file that only names folders: it may come, change and go
    harmless: bool = False


@dataclass
class Undone:
    aside: list[Path] = field(default_factory=list)
    back: list[Path] = field(default_factory=list)


@dataclass
class _Folder:
    """A folder on the way to these files. Moving it away would take its files out of sight."""

    path: Path
    link: str | None
    real: str
    fd: int


def _below(path: Path, home: Path) -> bool:
    return home in path.parents


def _listed(name: str) -> list[Path]:
    parts = (os.environ.get(name) or "").split(os.pathsep)
    return [Path(os.path.normpath(p)) for p in parts if os.path.isabs(p)]


def _once(paths: list[Path]) -> list[Path]:
    return list(dict.fromkeys(paths))


def _code_lines(path: Path) -> bool:
    """Whether a ``.pth`` file runs something. One that only names folders does not."""
    try:
        text = path.read_bytes()[:_COPIED].decode("latin-1").removeprefix("\u00ef\u00bb\u00bf")
    except OSError:
        return True
    return any(line.startswith(("import ", "import\t")) for line in text.splitlines())


def _named_folders(path: Path) -> list[Path]:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    named = [line.strip() for line in lines if line.strip() and line[0] != "#"]
    return [path.parent / n for n in named[:200] if "\0" not in n and not n.startswith("import")]


class Programs:
    def __init__(self, home: Path, closed: Closed, folder: Path, copies: Path):
        self.home = Path(os.path.realpath(home))
        self.closed = closed
        self.folder = folder
        self.copies = copies
        self._lock = threading.RLock()
        self._running = 0
        self._folders: list[_Folder] = []
        self._missing: list[Path] = []
        self._known: dict[str, Entry] = {}
        self._gone: dict[str, dict[str, Any]] = {}
        self._loaded = False

    # ------------------------------------------------------------------ the places
    def program_folders(self) -> list[Path]:
        fixed = [self.home / ".local" / "bin", self.home / "bin"]
        return _once(fixed + [p for p in _listed("PATH") if _below(p, self.home)])

    def _system_programs(self) -> list[Path]:
        others = [p for p in _listed("PATH") if not _below(p, self.home) and p != self.home]
        return _once([Path(p) for p in SYSTEM_PROGRAMS] + others)

    def menu_folders(self) -> list[Path]:
        shared = self.home / ".local" / "share"
        found = [shared, shared / "flatpak" / "exports" / "share"]
        for name in ("XDG_DATA_HOME", "XDG_DATA_DIRS"):
            found += [p for p in _listed(name) if _below(p, self.home)]
        return _once([p / "applications" for p in found])

    def _system_menus(self) -> list[Path]:
        others = [p / "applications" for p in _listed("XDG_DATA_DIRS") if not _below(p, self.home)]
        return _once([Path(p) for p in SYSTEM_MENUS] + others)

    def _python_folders(self) -> list[Path]:
        return sorted(self.home.glob(".local/lib/python3*/site-packages"))

    # ------------------------------------------------------------------ what is there
    def _look(self) -> dict[str, Entry]:
        found: dict[str, Entry] = {}

        def add(path: Path, kind: str) -> None:
            if str(path) in found or len(found) >= _ENTRIES_MAX:
                return
            try:
                info = os.lstat(path)
                link = os.readlink(path) if stat.S_ISLNK(info.st_mode) else None
            except OSError:
                return
            found[str(path)] = Entry(
                kind,
                link,
                [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns],
                mode=stat.S_IMODE(info.st_mode),
                # an existing startup place is read-only in the box
                held=link is None and (kind == "startup" or stat.S_ISDIR(info.st_mode)),
            )

        for path in startup_places(self.home):
            add(path, "startup")
        for folder in self.program_folders():
            for path in _children(folder):
                if not path.is_dir():
                    add(path, "program")
        for folder in self.menu_folders():
            for above, below, names in os.walk(folder):
                for name in (*below, *names):
                    path = Path(above, name)
                    if _leads_away(path) or (name in names and name.endswith(".desktop")):
                        add(path, "menu")
        sites = self._python_folders()
        for site in list(sites):
            for path in _children(site):
                if path.name.endswith(".start"):
                    add(path, "python")
                elif path.name.endswith(".pth"):
                    add(path, "python")
                    if str(path) in found:
                        found[str(path)].harmless = not _code_lines(path)
                    sites += _named_folders(path)
        for site in _once(sites):
            for path in _children(site):
                if _CUSTOMIZE.match(path.name):
                    add(path, "python")
        return found

    def _menu_id(self, path: Path) -> str:
        for folder in self.menu_folders():
            if folder in path.parents:
                return str(path.relative_to(folder)).replace(os.sep, "-")
        return path.name

    def _covers(self, path: Path, kind: str, known: dict[str, Entry]) -> bool:
        """Whether something new takes the place of what is there."""
        if self.closed.own(path) or kind in ("startup", "python"):
            return True
        if kind == "menu" and _leads_away(path):
            return True  # what is in there can change at any time, out of sight
        others = [Path(p) for p, e in known.items() if e.kind == kind and p != str(path)]
        if kind == "program":
            return any(os.path.lexists(p / path.name) for p in self._system_programs()) or any(
                p.name == path.name for p in others
            )
        name = self._menu_id(path)
        if any(self._menu_id(p) == name for p in others):
            return True
        # a system entry may lie in a folder below, which is part of its name
        parts = name.split("-")
        below = [Path(*parts[:n], "-".join(parts[n:])) for n in range(min(len(parts), 6))]
        return any(os.path.lexists(m / b) for m in self._system_menus() for b in below)

    def in_the_way(self, path: Path) -> bool:
        """Whether a file written to ``path`` covers or replaces a program or a menu entry.
        ``path`` has a real folder; its last part may be a link."""
        kind = ""
        for folder in self.program_folders():
            if path.parent in (folder, Path(os.path.realpath(folder))):
                kind, path = "program", folder / path.name
                break
        else:
            for folder in self.menu_folders():
                for spot in (folder, Path(os.path.realpath(folder))):
                    if not kind and spot in path.parents and path.name.endswith(".desktop"):
                        kind, path = "menu", folder / path.relative_to(spot)
        if not kind:
            return False
        with self._lock:
            self._load()
            return (
                os.path.lexists(path)
                or str(path) in self._gone
                or self._covers(path, kind, self._look())
            )

    # ------------------------------------------------------------------ before a command
    def begin(self, seconds: float) -> list[Path]:
        """Take the state down. What is returned has to be held in place by the box."""
        with self._lock:
            if self._running == 0:
                self.recover()
                self._refresh()
                self._open_folders()
            self._running += 1
            try:
                self._mark(seconds)
            except BaseException:
                self._leave()
                raise
            return [Path(p) for p, e in self._known.items() if e.held and e.kind != "startup"]

    def _refresh(self) -> None:
        before, self._known = self._known, self._look()
        self.folder.mkdir(parents=True, exist_ok=True)
        room = _COPIED_ALL
        for path, entry in self._known.items():
            entry.own = self._is_own(Path(path), entry)
            if entry.link is not None or entry.held:
                continue
            old = before.get(path)
            size = entry.sign[1]
            if size > _COPIED or size > room or not stat.S_ISREG(os.lstat(path).st_mode):
                entry.held = True
                continue
            room -= size
            if old and old.sha and old.sign == entry.sign and (self.folder / old.sha).exists():
                entry.sha = old.sha
                continue
            raw = _read(Path(path))
            if raw is None:
                entry.held = True
                continue
            entry.sha = hashlib.sha256(raw).hexdigest()
            if not (self.folder / entry.sha).exists():
                self._write(entry.sha, raw)
        last = time.time() - _GONE_DAYS * 86400
        self._gone = {
            p: g for p, g in self._gone.items() if g["time"] > last and p not in self._known
        }
        used = {e.sha for e in self._known.values()}
        for blob in _children(self.folder):
            if len(blob.name) == 64 and blob.name not in used:
                blob.unlink(missing_ok=True)

    def _is_own(self, path: Path, entry: Entry) -> bool:
        return self.closed.own(path) or (
            entry.link is not None and self.closed.own(os.path.realpath(path))
        )

    def _open_folders(self) -> None:
        local = self.home / ".local"
        on_the_way = [local, local / "share", *self.program_folders(), *self.menu_folders()]
        self._missing = []
        for path in sorted(_once(on_the_way)):
            try:
                link = os.readlink(path) if path.is_symlink() else None
                fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            except OSError:
                if not os.path.lexists(path):
                    self._missing.append(path)
                continue
            self._folders.append(_Folder(path, link, os.path.realpath(path), fd))

    # ------------------------------------------------------------------ on disk
    def _write(self, name: str, raw: bytes) -> None:
        part = self.folder / f"{name}.part"
        part.write_bytes(raw)
        keep_private(part)
        os.replace(part, self.folder / name)

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            kept = json.loads((self.folder / "known.json").read_text(encoding="utf-8"))
            self._known = {str(p): Entry(**e) for p, e in kept["known"].items()}
            self._gone = {
                str(p): {"was": str(g["was"]), "time": float(g["time"])}
                for p, g in kept["gone"].items()
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._known, self._gone = {}, {}

    def _save(self) -> None:
        kept = {"known": {p: vars(e) for p, e in self._known.items()}, "gone": self._gone}
        self._write("known.json", json.dumps(kept).encode())

    def _mark(self, seconds: float) -> None:
        """Say on disk that commands are under way, and until when at the latest."""
        began, until = time.time(), time.time() + seconds
        if self._running > 1:
            try:
                kept = json.loads((self.folder / "running").read_text(encoding="utf-8"))
                began, until = float(kept["began"]), max(until, float(kept["until"]))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        else:
            self._save()
        self._write("running", json.dumps({"began": began, "until": until}).encode())

    def recover(self) -> Undone:
        """The helper was ended while a command ran: look now. Only what changed while it could
        still run counts, the rest is the person's own work since then."""
        with self._lock:
            self._load()
            undone = Undone()
            marker = self.folder / "running"
            if self._running or not marker.exists():
                return undone
            try:
                kept = json.loads(marker.read_text(encoding="utf-8"))
                span = (float(kept["began"]) - 2, float(kept["until"]) + 2)
            except (OSError, ValueError, KeyError, TypeError):
                span = (0.0, marker.stat().st_mtime + 900)
            self._compare(undone, span)
            self._save()
            marker.unlink(missing_ok=True)
            return undone

    # ------------------------------------------------------------------ after a command
    def end(self) -> Undone:
        """Look at what the command left behind. It and all it started have to be over."""
        undone = Undone()
        with self._lock:
            try:
                self._folders_back(undone)
                self._compare(undone, None)
                self._save()
            finally:
                self._leave()
        return undone

    def _leave(self) -> None:
        self._running -= 1
        if self._running == 0:
            for folder in self._folders:
                os.close(folder.fd)
            self._folders = []
            (self.folder / "running").unlink(missing_ok=True)

    def _folders_back(self, undone: Undone) -> None:
        for path in self._missing:
            if path.is_symlink():
                self._aside(path, undone)
        for one in self._folders:
            link = os.readlink(one.path) if one.path.is_symlink() else None
            if link != one.link:
                if os.path.lexists(one.path):
                    self._aside(one.path, undone)
                if one.link is not None:
                    self._put(one.path, undone, link=one.link)
            here = os.fstat(one.fd)
            with contextlib.suppress(OSError):
                if os.path.samestat(os.stat(one.real, follow_symlinks=False), here):
                    continue
            now = os.readlink(f"/proc/self/fd/{one.fd}")
            if now.endswith(" (deleted)") or not os.path.lexists(now):
                continue
            if os.path.lexists(one.real):
                self._aside(Path(one.real), undone)
            try:
                with self._at(Path(now)) as was, self._at(Path(one.real)) as to:
                    os.rename(was, to)
                undone.back.append(one.path)
            except OSError:
                logger.exception("a folder could not be put back")

    def _compare(self, undone: Undone, span: tuple[float, float] | None) -> None:
        now = self._look()
        for name, entry in now.items():
            path = Path(name)
            if span is not None and not span[0] <= entry.sign[3] / 1e9 <= span[1]:
                continue
            if entry.harmless:
                continue
            was = self._known.get(name)
            if was is None:
                gone = self._gone.get(name)
                if gone and gone["was"] == self._content(path, entry):
                    continue
                if gone or self._covers(path, entry.kind, self._known):
                    self._aside(path, undone)
            elif not self._same(path, was, entry):
                self._aside(path, undone)
                self._restore(path, was, undone)
        for name, was in self._known.items():
            if name in now:
                continue
            path = Path(name)
            if was.own:
                if os.path.lexists(path):  # something of another kind, such as a folder
                    self._aside(path, undone)
                self._restore(path, was, undone)
            elif was.kind in ("program", "menu"):
                self._gone[name] = {"was": was.sha or was.link or "", "time": time.time()}

    def _content(self, path: Path, entry: Entry) -> str:
        if entry.link is not None:
            return entry.link
        raw = _read(path)
        return hashlib.sha256(raw).hexdigest() if raw is not None else ""

    def _same(self, path: Path, was: Entry, now: Entry) -> bool:
        if was.link is not None or now.link is not None:
            return was.link == now.link
        # What is held cannot have been changed by the command, so somebody else did.
        return was.held or was.sign == now.sign or was.sha == self._content(path, now)

    def accept(self, path: Path) -> None:
        """A file the person agreed to was written while a command runs: it stays."""
        with self._lock:
            self._load()
            for name, entry in self._look().items():
                spot = Path(name)
                real = Path(os.path.realpath(spot.parent)) / spot.name
                if path == real or real in path.parents or path == Path(os.path.realpath(spot)):
                    self._gone.pop(name, None)
                    if not self._running:
                        continue
                    raw = None if entry.link is not None or entry.held else _read(spot)
                    if raw is not None:
                        entry.sha = hashlib.sha256(raw).hexdigest()
                        self._write(entry.sha, raw)
                    entry.own = self._is_own(spot, entry)
                    self._known[name] = entry
            if self.folder.exists():
                self._save()

    @contextlib.contextmanager
    def writing(self) -> Iterator[None]:
        """Nothing is looked at while a file is being put in its place."""
        with self._lock:
            yield

    # ------------------------------------------------------------------ taking away, putting back
    @contextlib.contextmanager
    def _at(self, path: Path) -> Iterator[str]:
        """A name for ``path`` that stays with its folder. Another command may still run and put
        a link in the folder's place; it must not lead this into the closed places."""
        fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            if self.closed.holds(os.readlink(f"/proc/self/fd/{fd}")):
                raise PermissionError(f"{path.parent} leads into a closed place")
            yield f"/proc/self/fd/{fd}/{path.name}"
        finally:
            os.close(fd)

    def _aside(self, path: Path, undone: Undone) -> None:
        folder = self.copies / (time.strftime("%Y-%m-%d_%H-%M-%S") + "_startup")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with self._at(path) as here:
                shutil.move(here, folder / f"{path.name[:200]}-{uuid.uuid4().hex[:4]}")
            undone.aside.append(path)
        except OSError:
            logger.exception("a file a command left behind could not be taken away")

    def _restore(self, path: Path, was: Entry, undone: Undone) -> None:
        if was.link is not None:
            self._put(path, undone, link=was.link)
            return
        raw = _read(self.folder / was.sha) if was.sha else None
        if raw is None:
            logger.error("no copy of a replaced program is left: {}", path)
            return
        self._put(path, undone, raw=raw, was=was)

    def _put(
        self,
        path: Path,
        undone: Undone,
        *,
        link: str | None = None,
        raw: bytes = b"",
        was: Entry | None = None,
    ) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with self._at(path) as here:
                if link is not None:
                    os.symlink(link, here)
                else:
                    assert was is not None
                    fd = os.open(here, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "wb") as file:
                        file.write(raw)
                        file.flush()
                        if sys.platform != "win32":
                            os.fchmod(file.fileno(), was.mode & 0o777)
                    os.utime(here, ns=(was.sign[2], was.sign[2]))
            undone.back.append(path)
        except OSError:
            logger.exception("a replaced file could not be put back")


def _leads_away(path: Path) -> bool:
    """A link to a folder, or to nothing yet, in a menu folder: a desktop follows it, and every
    entry in there counts."""
    return path.is_symlink() and not path.is_file()


def _children(folder: Path) -> list[Path]:
    try:
        return [folder / name for name in sorted(os.listdir(folder))]
    except OSError:
        return []


def _read(path: Path) -> bytes | None:
    """An ordinary file of a modest size, or None."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        try:
            raw = file.read(_COPIED + 1)
        except OSError:
            return None
    return raw if len(raw) <= _COPIED else None


__all__ = ["Programs", "Undone"]
