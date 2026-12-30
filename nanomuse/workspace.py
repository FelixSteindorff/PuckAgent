"""What in the agent's workspace is its own machinery and never leaves it.

The browser's profile holds sign-ins, and the data directory, when it lies inside the workspace,
holds the vault. Neither is listed, served, starred or sent anywhere. Every place that hands out
a file asks here.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from pathlib import Path

#: folders of installed packages; not secret, and nobody's work
PACKAGES = frozenset(("node_modules", "__pycache__", "venv", "site-packages"))


def browser_profile(workspace: Path) -> Path:
    """Where the browser tool keeps its persistent profile: cookies, sign-ins, caches."""
    return workspace / "browser-profile"


def private_dirs(workspace: Path, *others: Path) -> tuple[Path, ...]:
    """The browser's profile, and those of ``others`` that lie inside the workspace."""
    ws = workspace.resolve()
    inside = [p.resolve() for p in others]
    return (browser_profile(ws).resolve(), *(p for p in inside if ws in p.parents))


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
