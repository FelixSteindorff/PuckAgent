"""What in the agent's workspace is its own machinery and never leaves it.

The browser's profile holds sign-ins, and the data directory, when it lies inside the workspace,
holds the vault. Neither is listed, served, starred or sent anywhere. Every place that hands out
a file asks here.
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import IO, Any

from nanomuse import apart

#: folders of installed packages; not secret, and nobody's work
PACKAGES = frozenset(("node_modules", "__pycache__", "venv", "site-packages"))

#: how a path is opened without following a link; Windows does not know them and gets no further
#: than ``apart.on()``
FOLDER: int = getattr(os, "O_DIRECTORY", 0)
NO_LINK: int = getattr(os, "O_NOFOLLOW", 0)
NO_WAIT: int = getattr(os, "O_NONBLOCK", 0)


def browser_profile(workspace: Path) -> Path:
    """Where the browser tool keeps its persistent profile: cookies, sign-ins, caches. In the
    data directory where the agent's commands have a user of their own, who may not reach it."""
    return apart.browser_profile() or workspace / "browser-profile"


def private_dirs(workspace: Path, *others: Path) -> tuple[Path, ...]:
    """The browser's profile, and those of ``others`` that lie inside the workspace."""
    ws = workspace.resolve()
    inside = [p.resolve() for p in others]
    profiles = {ws / "browser-profile", browser_profile(ws)}
    return (*(p.resolve() for p in profiles), *(p for p in inside if ws in p.parents))


def is_private(target: Path, private: Iterable[Path]) -> bool:
    """Whether ``target`` is one of these folders or in it. Upper and lower case count as the
    same: on macOS and Windows both open the same file."""
    parts = tuple(p.casefold() for p in target.resolve().parts)
    for folder in private:
        own = tuple(p.casefold() for p in folder.parts)
        if parts[: len(own)] == own:
            return True
    return False


def walk(workspace: Path, private: Iterable[Path]) -> Iterator[Path]:
    """The files a person may see, without hidden ones, packages and private folders."""
    private = tuple(private)
    for root, dirs, files in os.walk(workspace):
        here = Path(root)
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".") and d not in PACKAGES and not is_private(here / d, private)
        ]
        for name in files:
            path = here / name
            # a link is judged by where it leads
            if not name.startswith(".") and path.is_file() and not is_private(path, private):
                yield path


# ------------------------------------------------------------------ files a command may move
def open_inside(root: Path, path: Path, mode: str = "rb", **options: Any) -> IO[Any]:
    """Open a file below ``root`` for Puck.

    Where the agent's commands have a user of their own, they can still change the workspace
    while Puck works in it, and put a link to one of Puck's own files in the place of a folder.
    There every step of the path is opened without following a link, and only an ordinary file
    counts. ``path`` is one whose links were resolved, or that should have none. Elsewhere this
    is ``path.open``.
    """
    if not apart.on():
        return path.open(mode, **options)
    parts = path.relative_to(root).parts
    if not parts or ".." in parts:
        raise PermissionError(f"{path} is not a file in {root}")
    kind = mode.replace("b", "").replace("t", "")
    flags = {
        "r": os.O_RDONLY,
        "w": os.O_WRONLY | os.O_CREAT,
        "a": os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        "x": os.O_WRONLY | os.O_CREAT | os.O_EXCL,
    }[kind]
    folder = os.open(root, os.O_RDONLY | FOLDER)
    try:
        for part in parts[:-1]:
            if kind != "r":
                try:
                    os.mkdir(part, dir_fd=folder)
                except FileExistsError:
                    pass
            inner = os.open(part, os.O_RDONLY | FOLDER | NO_LINK, dir_fd=folder)
            os.close(folder)
            folder = inner
        # without waiting: a pipe left there would hold Puck up
        fd = os.open(parts[-1], flags | NO_LINK | NO_WAIT, 0o666, dir_fd=folder)
    finally:
        os.close(folder)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PermissionError(f"{path} is not an ordinary file")
        if kind == "w":
            os.ftruncate(fd, 0)
        return os.fdopen(fd, mode, **options)
    except BaseException:
        os.close(fd)
        raise


def open_checked(path: Path) -> IO[bytes]:
    """Open a file that was looked at before, by its whole path: like :func:`open_inside`, so a
    link that was put there since is not followed."""
    path = path.absolute()
    return open_inside(Path(path.anchor), path)


def read_inside(root: Path, path: Path) -> bytes:
    with open_inside(root, path) as file:
        return bytes(file.read())


def write_inside(root: Path, path: Path, data: bytes) -> None:
    with open_inside(root, path, "wb") as file:
        file.write(data)


def copy_inside(source: Path, root: Path, path: Path) -> None:
    with source.open("rb") as come, open_inside(root, path, "wb") as go:
        shutil.copyfileobj(come, go)
